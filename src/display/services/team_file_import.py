"""
Import the teams of a contest from a CSV file: a "check" (dry run, changes nothing) and an
"import" that re-parses and re-validates the file itself and registers every ready row.

Every team is made through exactly the functions the "Add team" form uses
(``_resolve_team_member``, ``get_or_create_aeroplane``, ``get_or_create_club`` and
``commit_team_registration``), so the rules are the form's rules: a pilot cannot be in two teams of
one contest, an e-mail that exists is that existing person (never changed), aircraft and club are
found by exact registration/name and never changed when they exist.

Privacy: nothing about a person who already exists is ever put in a result, except that the address
matched somebody ("existing person"). Names in the result always come from the uploaded file.

The file is untrusted text: it is decoded, cut into cells and read as plain strings. Nothing is
evaluated and no cell is ever used as a path.
"""

import csv
import io
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Optional

from django.core.exceptions import ValidationError as CoreValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django_countries import countries
from rest_framework.exceptions import ValidationError as DrfValidationError

from display.models import Aeroplane, Club, Contest, ContestTeam, Person
from display.services.capacity_enforcement import _get_owner_person_id, assert_can_register_team
from display.utilities.tracking_definitions import (
    TRACKING_COPILOT,
    TRACKING_DEVICE,
    TRACKING_PILOT,
    TRACKING_PILOT_AND_COPILOT,
    TrackingService,
)

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 1024 * 1024
MAX_ROWS = 500
DEFAULT_AIR_SPEED = 70.0  # the form's default (teamRegistrationDefaults.air_speed)

# canonical column name -> required?
COLUMNS = {
    "pilot_first_name": True,
    "pilot_last_name": True,
    "pilot_email": True,
    "copilot_first_name": False,
    "copilot_last_name": False,
    "copilot_email": False,
    "aircraft_registration": True,
    "aircraft_type": False,
    "aircraft_colour": False,
    "club": True,
    "club_country": False,
    "airspeed": False,
    "tracking_device": False,
    "tracker_device_id": False,
    "tracking_service": False,
}
REQUIRED_COLUMNS = [name for name, required in COLUMNS.items() if required]

TRACKING_DEVICE_WORDS = {
    "pilot_app": TRACKING_PILOT,
    "copilot_app": TRACKING_COPILOT,
    "either_app": TRACKING_PILOT_AND_COPILOT,
    "pilot_app_or_copilot_app": TRACKING_PILOT_AND_COPILOT,
    "device": TRACKING_DEVICE,
}
TRACKING_SERVICE_WORDS = {
    "airsports": TrackingService.TRACCAR.value,
    "traccar": TrackingService.TRACCAR.value,
    "flymaster": TrackingService.FLY_MASTER.value,
}

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏ -‮⁠﻿]")

TEMPLATE_CSV = (
    "pilot_first_name,pilot_last_name,pilot_email,copilot_first_name,copilot_last_name,copilot_email,"
    "aircraft_registration,aircraft_type,aircraft_colour,club,club_country,airspeed,tracking_device,"
    "tracker_device_id,tracking_service\r\n"
    "Anna,Exampleson,anna.exampleson@example.org,Bo,Sampleman,bo.sampleman@example.org,"
    "LN-ABC,Cessna 172,White and red,Example Flying Club,NO,90,pilot_app,,airsports\r\n"
    "Carl,Testberg,carl.testberg@example.org,,,,LN-XYZ,Piper PA-28,Blue,Example Flying Club,NO,80,device,"
    "TRACKER-0001,airsports\r\n"
)


class TeamFileError(Exception):
    """The whole file is unusable (as opposed to a single bad row)."""


@dataclass
class ParsedFile:
    rows: list[tuple[int, dict]]  # (row number as the organiser sees it in the sheet, canonical column -> text)
    notices: list[str] = field(default_factory=list)


def _clean_cell(value: Optional[str]) -> str:
    return _CONTROL_CHARACTERS.sub(" ", value or "").strip()


def _normalise_header(header: str) -> str:
    return re.sub(r"[\s_\-]+", "", _clean_cell(header).casefold())


_HEADER_LOOKUP = {_normalise_header(name): name for name in COLUMNS}
# Extra spellings an organiser may plausibly use
_HEADER_LOOKUP.update(
    {
        "aeroplaneregistration": "aircraft_registration",
        "airplaneregistration": "aircraft_registration",
        "registration": "aircraft_registration",
        "aeroplanetype": "aircraft_type",
        "aeroplanecolour": "aircraft_colour",
        "aircraftcolor": "aircraft_colour",
        "clubname": "club",
        "airspeedknots": "airspeed",
        "airspeedkts": "airspeed",
    }
)


def _detect_delimiter(text: str) -> str:
    first_line = text.split("\n", 1)[0]
    best, best_count = ",", 0
    for candidate in (",", ";", "\t"):
        try:
            count = len(next(csv.reader([first_line], delimiter=candidate)))
        except (csv.Error, StopIteration):
            count = 0
        if count > best_count:
            best, best_count = candidate, count
    return best


def parse_team_file(filename: str, content: bytes) -> ParsedFile:
    """Turn the uploaded bytes into rows of plain text keyed by canonical column name."""
    if len(content) > MAX_FILE_BYTES:
        raise TeamFileError(
            f"The file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB. Split it into smaller files."
        )
    if not content.strip():
        raise TeamFileError("The file is empty.")
    if content[:4] == b"PK\x03\x04" or content[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise TeamFileError(
            "This looks like an Excel file. Only CSV files can be imported: in Excel choose "
            "File > Save as > CSV UTF-8 (comma delimited), then upload that file."
        )
    if b"\x00" in content or content[:4] == b"%PDF" or content[:3] == b"\xff\xd8\xff" or content[:4] == b"\x89PNG":
        raise TeamFileError("This is not a text file. Upload a CSV file (UTF-8).")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise TeamFileError(
            "The file is not UTF-8 text. In your spreadsheet program save it as 'CSV UTF-8' and upload that file."
        )
    # Only a very low share of control characters can be a text file with a stray character
    suspicious = sum(1 for char in text if ord(char) < 32 and char not in "\r\n\t")
    if suspicious > max(5, len(text) // 100):
        raise TeamFileError("This is not a text file. Upload a CSV file (UTF-8).")

    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar='"')
    records: list[list[str]] = []
    try:
        for record in reader:
            records.append(record)
            if len(records) > MAX_ROWS * 4 + 10:  # blank lines are free, but not unlimited
                raise TeamFileError(f"The file has more than {MAX_ROWS} rows.")
    except csv.Error as exc:
        raise TeamFileError(f"The file could not be read as CSV: {exc}")

    if not records or not any(_clean_cell(cell) for cell in records[0]):
        raise TeamFileError("The first row must be the header row with the column names.")

    notices: list[str] = []
    column_of_index: dict[int, str] = {}
    seen: dict[str, int] = {}
    ignored = []
    for index, raw_header in enumerate(records[0]):
        header = _clean_cell(raw_header)
        if not header:
            continue
        canonical = _HEADER_LOOKUP.get(_normalise_header(header))
        if canonical is None:
            ignored.append(header)
            continue
        if canonical in seen:
            raise TeamFileError(f"The column '{canonical}' appears twice in the header row.")
        seen[canonical] = index
        column_of_index[index] = canonical
    if ignored:
        notices.append("These columns are not used and were ignored: " + ", ".join(ignored) + ".")
    missing = [name for name in REQUIRED_COLUMNS if name not in seen]
    if missing:
        raise TeamFileError("The header row is missing these required columns: " + ", ".join(missing) + ".")

    rows: list[tuple[int, dict]] = []
    for offset, record in enumerate(records[1:], start=2):
        cleaned = [_clean_cell(cell) for cell in record]
        if not any(cleaned):
            continue
        rows.append(
            (
                offset,
                {column: cleaned[index] if index < len(cleaned) else "" for index, column in column_of_index.items()},
            )
        )
        if len(rows) > MAX_ROWS:
            raise TeamFileError(f"The file has more than {MAX_ROWS} teams. Split it into smaller files.")
    if not rows:
        raise TeamFileError("The file has a header row but no teams.")
    return ParsedFile(rows=rows, notices=notices)


def _valid_email(value: str) -> bool:
    try:
        validate_email(value)
    except CoreValidationError:
        return False
    return len(value) <= 254


def _country_code(value: str) -> Optional[str]:
    if not value:
        return ""
    code = value.upper()
    if len(code) == 2 and code in countries:
        return code
    found = countries.by_name(value)
    return found or None


@dataclass
class RowResult:
    row: int
    pilot_name: str
    copilot_name: str = ""
    status: str = "error"  # ready | already_registered | error  (after an import: imported | ...)
    errors: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    plan: dict = field(default_factory=dict)
    # An optional non-blocking message from the registration service about this row, shown with its notices
    notice: str = ""
    # Not serialised: what the import needs
    data: dict = field(default_factory=dict, repr=False)

    def as_dict(self) -> dict:
        return {
            "row": self.row,
            "pilot_name": self.pilot_name,
            "copilot_name": self.copilot_name,
            "status": self.status,
            "errors": self.errors,
            "notices": self.notices,
            "plan": self.plan,
            "notice": self.notice,
        }


def _validate_fields(raw: dict, result: RowResult) -> None:
    """The form's field rules, applied to one row's text. Fills result.data or result.errors."""
    errors = result.errors
    get = lambda name: raw.get(name, "")  # noqa: E731

    pilot_first, pilot_last, pilot_email = get("pilot_first_name"), get("pilot_last_name"), get("pilot_email")
    if not pilot_first:
        errors.append("Pilot first name is missing.")
    if not pilot_last:
        errors.append("Pilot last name is missing.")
    if len(pilot_first) > 200 or len(pilot_last) > 200:
        errors.append("Pilot name is too long (200 characters at most).")
    if not pilot_email:
        errors.append("Pilot e-mail is missing.")
    elif not _valid_email(pilot_email):
        errors.append("Pilot e-mail is not a valid address.")

    copilot_parts = [get("copilot_first_name"), get("copilot_last_name"), get("copilot_email")]
    copilot = None
    if any(copilot_parts):
        if not all(copilot_parts):
            errors.append("Co-pilot needs first name, last name and e-mail, or all three left empty.")
        elif not _valid_email(copilot_parts[2]):
            errors.append("Co-pilot e-mail is not a valid address.")
        elif len(copilot_parts[0]) > 200 or len(copilot_parts[1]) > 200:
            errors.append("Co-pilot name is too long (200 characters at most).")
        else:
            copilot = {"first_name": copilot_parts[0], "last_name": copilot_parts[1], "email": copilot_parts[2]}
            if pilot_email and copilot_parts[2].casefold() == pilot_email.casefold():
                errors.append("The pilot and co-pilot cannot be the same person.")

    registration = get("aircraft_registration")
    if not registration:
        errors.append("Aircraft registration is missing.")
    elif len(registration) > 20:
        errors.append("Aircraft registration is too long (20 characters at most).")
    if len(get("aircraft_type")) > 50:
        errors.append("Aircraft type is too long (50 characters at most).")
    if len(get("aircraft_colour")) > 40:
        errors.append("Aircraft colour is too long (40 characters at most).")

    club = get("club")
    if not club:
        errors.append("Club is missing.")
    elif len(club) > 200:
        errors.append("Club name is too long (200 characters at most).")
    club_country = _country_code(get("club_country"))
    if club_country is None:
        errors.append(f"Club country '{get('club_country')}' is not a country code (like NO) or a country name.")

    air_speed = DEFAULT_AIR_SPEED
    if get("airspeed"):
        try:
            air_speed = float(get("airspeed").replace(",", "."))
        except ValueError:
            air_speed = math.nan
        if not math.isfinite(air_speed) or air_speed <= 0:
            errors.append(f"Airspeed '{get('airspeed')}' is not a positive number (knots).")

    device_word = re.sub(r"[\s\-]+", "_", get("tracking_device").casefold()) or "pilot_app"
    tracking_device = TRACKING_DEVICE_WORDS.get(device_word)
    if tracking_device is None:
        errors.append(
            f"Tracking device '{get('tracking_device')}' is not one of: pilot_app, copilot_app, either_app, device."
        )
    service_word = get("tracking_service").casefold() or "airsports"
    tracking_service = TRACKING_SERVICE_WORDS.get(service_word)
    if tracking_service is None:
        errors.append(f"Tracking service '{get('tracking_service')}' is not one of: airsports, flymaster.")

    device_id = get("tracker_device_id")
    if tracking_device == TRACKING_DEVICE:
        if not device_id:
            errors.append("Tracker device id is required when the tracking device is 'device'.")
        elif len(device_id) > 100:
            errors.append("Tracker device id is too long (100 characters at most).")
    else:
        if device_id:
            result.notices.append("Tracker device id is ignored because the tracking device is not 'device'.")
        device_id = ""
        if tracking_device == TRACKING_COPILOT and copilot is None:
            # ContestTeam.clean() refuses this at import
            errors.append("The tracking device is the co-pilot's app (copilot_app), but the row has no co-pilot.")

    if errors:
        return
    result.data = {
        "pilot": {"first_name": pilot_first, "last_name": pilot_last, "email": pilot_email},
        "copilot": copilot,
        "registration": registration,
        "aircraft_type": get("aircraft_type"),
        "aircraft_colour": get("aircraft_colour"),
        "club": club,
        "club_country": club_country,
        "tracking_data": {
            "air_speed": air_speed,
            "tracking_service": tracking_service,
            "tracking_device": tracking_device,
            "tracker_device_id": device_id,
        },
    }


def _person_by_email(email: str) -> Optional[Person]:
    return Person.objects.filter(email__iexact=email).first()


def _same_name(person: Person, first_name: str, last_name: str) -> bool:
    return (person.first_name or "").strip().casefold() == first_name.casefold() and (
        person.last_name or ""
    ).strip().casefold() == last_name.casefold()


def check_rows(contest: Contest, parsed: ParsedFile) -> list[RowResult]:
    """Validate every row against the form's rules and against this contest. Changes nothing."""
    # Capacity is contest wide (not per team) except for the owner's own team, which is exempt.
    capacity_error = None
    try:
        assert_can_register_team(contest, None)
    except CoreValidationError as exc:
        capacity_error = " ".join(exc.messages)
    owner_person_id = _get_owner_person_id(contest) if capacity_error else None

    results: list[RowResult] = []
    claimed: dict[str, int] = {}  # e-mail (casefolded) -> row number that will register this person
    for row_number, raw in parsed.rows:
        pilot_name = f"{raw.get('pilot_first_name', '')} {raw.get('pilot_last_name', '')}".strip() or "(no name)"
        result = RowResult(row=row_number, pilot_name=pilot_name)
        copilot_name = f"{raw.get('copilot_first_name', '')} {raw.get('copilot_last_name', '')}".strip()
        result.copilot_name = copilot_name
        results.append(result)
        _validate_fields(raw, result)
        if result.errors:
            continue
        data = result.data
        pilot_email = data["pilot"]["email"]
        pilot = _person_by_email(pilot_email)
        copilot = _person_by_email(data["copilot"]["email"]) if data["copilot"] else None

        if pilot is not None:
            in_team_as_pilot = ContestTeam.objects.filter(contest=contest, team__crew__member1=pilot).exists()
            in_team_as_copilot = ContestTeam.objects.filter(contest=contest, team__crew__member2=pilot).exists()
            if in_team_as_pilot and not in_team_as_copilot:
                result.status = "already_registered"
                result.notices.append("This pilot is already registered in a team of this contest; nothing to do.")
                result.plan = {"team": "existing"}
                claimed[pilot_email.casefold()] = row_number
                continue
            if in_team_as_copilot:
                result.errors.append("The pilot is already registered as co-pilot in a different team of this contest.")
        if (
            copilot is not None
            and ContestTeam.objects.filter(
                Q(team__crew__member1=copilot) | Q(team__crew__member2=copilot), contest=contest
            ).exists()
        ):
            result.errors.append("The co-pilot is already registered in a team of this contest.")

        for label, email in (
            ("pilot", pilot_email),
            ("co-pilot", data["copilot"]["email"] if data["copilot"] else None),
        ):
            if email and email.casefold() in claimed:
                result.errors.append(
                    f"The {label} is also in the team of row {claimed[email.casefold()]}; a person can be in "
                    "only one team of a contest."
                )
        if result.errors:
            continue

        if capacity_error and not (pilot is not None and pilot.pk == owner_person_id):
            result.errors.append(capacity_error)
            continue

        aeroplane = Aeroplane.objects.filter(registration=data["registration"]).exists()
        club = Club.objects.filter(name=data["club"]).exists()
        for label, person, entry in (("Pilot", pilot, data["pilot"]), ("Co-pilot", copilot, data["copilot"])):
            if person is not None and not _same_name(person, entry["first_name"], entry["last_name"]):
                result.notices.append(
                    f"{label}: the e-mail belongs to an existing person; the existing record is used and the name "
                    "in the file is not applied."
                )
        result.plan = {
            "team": "new",
            "pilot": "existing" if pilot is not None else "new",
            "copilot": None if data["copilot"] is None else ("existing" if copilot is not None else "new"),
            "aircraft": "existing" if aeroplane else "new",
            "club": "existing" if club else "new",
        }
        if aeroplane and (data["aircraft_type"] or data["aircraft_colour"]):
            result.notices.append("The aircraft already exists; its type and colour are not changed.")
        if club and data["club_country"]:
            result.notices.append("The club already exists; its country is not changed.")
        result.status = "ready"
        claimed[pilot_email.casefold()] = row_number
        if data["copilot"]:
            claimed[data["copilot"]["email"].casefold()] = row_number
    return results


def _import_one(contest: Contest, data: dict) -> None:
    """Make one team, exactly as the "Add team" form does. Raises on any problem; the caller rolls back."""
    from display.serialisers import _resolve_team_member
    from display.services.team_registration import (
        commit_team_registration,
        get_or_create_aeroplane,
        get_or_create_club,
    )

    def member(entry):
        existing = _person_by_email(entry["email"])
        if existing is not None:
            return _resolve_team_member({"mode": "existing", "person": existing}, allow_skip=False)
        return _resolve_team_member(
            {
                "mode": "create",
                "first_name": entry["first_name"],
                "last_name": entry["last_name"],
                "email": entry["email"],
            },
            allow_skip=False,
        )

    with transaction.atomic():
        pilot = member(data["pilot"])
        copilot = member(data["copilot"]) if data["copilot"] else None
        aeroplane = get_or_create_aeroplane(
            data["registration"],
            defaults={"type": data["aircraft_type"], "colour": data["aircraft_colour"], "picture": None},
        )
        club = get_or_create_club(data["club"], defaults={"country": data["club_country"], "logo": None})
        commit_team_registration(
            contest,
            pilot=pilot,
            copilot=copilot,
            aeroplane=aeroplane,
            club=club,
            tracking_data=dict(data["tracking_data"]),
        )


def import_rows(contest: Contest, results: list[RowResult]) -> list[RowResult]:
    """Register every ready row of one check_rows() evaluation, each team in its own transaction."""
    for result in results:
        if result.status != "ready":
            continue
        try:
            _import_one(contest, result.data)
        except (CoreValidationError, DrfValidationError):
            # The message of a registration conflict names the people already in the team, which
            # this organiser may not know: keep it out of the result (it is in the log).
            logger.info("Team file import row %s rejected", result.row, exc_info=True)
            result.status = "error"
            result.errors.append(
                "Rejected when registering: the pilot or co-pilot is already in a team of this contest, "
                "or the contest's limit is reached."
            )
        except Exception:
            logger.exception("Team file import row %s failed", result.row)
            result.status = "error"
            result.errors.append(
                "Could not be registered because of a problem on our side (for example the tracking service "
                "could not be reached). Nothing was saved for this row; try this row again later."
            )
        else:
            result.status = "imported"
    return results


def summarise(results: list[RowResult]) -> dict:
    counts = {"ready": 0, "imported": 0, "already_registered": 0, "error": 0}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return {"total": len(results), **counts}
