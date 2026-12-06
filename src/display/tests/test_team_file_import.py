"""
Import of a contest's teams from a CSV file: the parser/validator (display.services.team_file_import)
and the endpoints check_teams_file / import_teams_file / teams_file_template. All data is fictional.
"""

import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from display.models import Aeroplane, Club, Contest, ContestTeam, Crew, Person, Team
from display.services import team_file_import as tfi

HEADER = (
    "pilot_first_name,pilot_last_name,pilot_email,copilot_first_name,copilot_last_name,copilot_email,"
    "aircraft_registration,aircraft_type,aircraft_colour,club,club_country,airspeed,tracking_device,"
    "tracker_device_id,tracking_service"
)


def csv_bytes(*lines, header=HEADER, sep="\n"):
    return (sep.join([header, *lines]) + sep).encode()


def good_row(n=1, **overrides):
    values = {
        "pilot_first_name": f"Pia{n}",
        "pilot_last_name": "Exampleson",
        "pilot_email": f"pia{n}@example.org",
        "copilot_first_name": "",
        "copilot_last_name": "",
        "copilot_email": "",
        "aircraft_registration": f"LN-A{n:02d}",
        "aircraft_type": "Cessna 172",
        "aircraft_colour": "White",
        "club": "Example Flying Club",
        "club_country": "NO",
        "airspeed": "90",
        "tracking_device": "pilot_app",
        "tracker_device_id": "",
        "tracking_service": "airsports",
    }
    values.update(overrides)
    return ",".join(values[name] for name in tfi.COLUMNS)


def make_contest(owner):
    contest = Contest.objects.create(
        name="File import contest",
        time_zone="Europe/Oslo",
        start_time=datetime.datetime(2026, 10, 1, 9, 0, tzinfo=datetime.timezone.utc),
        finish_time=datetime.datetime(2026, 10, 1, 17, 0, tzinfo=datetime.timezone.utc),
        location="60.0,11.0",
    )
    contest.initialise(owner)
    return contest


def parse(content):
    return tfi.parse_team_file("teams.csv", content)


class ParserTests(TestCase):
    def test_comma_semicolon_and_tab(self):
        for sep in (",", ";", "\t"):
            header = HEADER.replace(",", sep)
            row = good_row(1).replace(",", sep)
            parsed = parse((header + "\n" + row + "\n").encode())
            self.assertEqual(len(parsed.rows), 1, sep)
            self.assertEqual(parsed.rows[0][1]["pilot_email"], "pia1@example.org")

    def test_bom_and_crlf_and_row_numbers(self):
        content = b"\xef\xbb\xbf" + csv_bytes(good_row(1), "", good_row(2), sep="\r\n")
        parsed = parse(content)
        self.assertEqual([number for number, _ in parsed.rows], [2, 4])

    def test_quoted_fields_with_separator_and_quote(self):
        row = good_row(1, club='"Club, with ""comma"""')
        parsed = parse(csv_bytes(row))
        self.assertEqual(parsed.rows[0][1]["club"], 'Club, with "comma"')

    def test_headers_tolerate_case_spaces_underscores(self):
        header = "Pilot First Name,PILOT-LAST-NAME,pilot_email,Aircraft Registration,Club"
        parsed = parse((header + "\nPia,Exampleson,pia@example.org,LN-ABC,Example Club\n").encode())
        self.assertEqual(parsed.rows[0][1]["aircraft_registration"], "LN-ABC")

    def test_unknown_column_is_ignored_with_notice(self):
        parsed = parse(csv_bytes(good_row(1) + ",hello", header=HEADER + ",favourite_colour"))
        self.assertIn("favourite_colour", parsed.notices[0])
        self.assertNotIn("favourite_colour", parsed.rows[0][1])

    def test_missing_required_column(self):
        with self.assertRaisesMessage(tfi.TeamFileError, "pilot_email"):
            parse(b"pilot_first_name,pilot_last_name,aircraft_registration,club\nA,B,LN-A,C\n")

    def test_duplicate_column(self):
        with self.assertRaisesMessage(tfi.TeamFileError, "twice"):
            parse(csv_bytes(good_row(1) + ",x", header=HEADER + ",club"))

    def test_empty_binary_and_excel_files_are_refused(self):
        for content, message in (
            (b"   \n", "empty"),
            (b"PK\x03\x04" + b"\x00" * 50, "Excel"),
            (b"\x00\x01\x02\x03" * 100, "not a text file"),
            (b"%PDF-1.4 hello", "not a text file"),
            ("pilot_first_name\n\xe9".encode("latin-1"), "UTF-8"),
        ):
            with self.assertRaisesMessage(tfi.TeamFileError, message):
                parse(content)

    def test_header_only_file(self):
        with self.assertRaisesMessage(tfi.TeamFileError, "no teams"):
            parse(HEADER.encode())

    def test_limits(self):
        with self.assertRaisesMessage(tfi.TeamFileError, "larger"):
            parse(b"a" * (tfi.MAX_FILE_BYTES + 1))
        with self.assertRaisesMessage(tfi.TeamFileError, "more than 500"):
            parse(csv_bytes(*[good_row(i) for i in range(1, 502)]))
        parsed = parse(csv_bytes(*[good_row(i) for i in range(1, 501)]))
        self.assertEqual(len(parsed.rows), 500)

    def test_control_characters_are_stripped_and_formulas_stay_text(self):
        row = good_row(1, pilot_first_name='=HYPERLINK("x")', pilot_last_name="+1\x07\x1b[31m", club="@SUM(A1)")
        cells = parse(csv_bytes(row)).rows[0][1]
        self.assertEqual(cells["pilot_first_name"], '=HYPERLINK("x")')
        self.assertNotIn("\x07", cells["pilot_last_name"])
        self.assertNotIn("\x1b", cells["pilot_last_name"])
        self.assertEqual(cells["club"], "@SUM(A1)")

    def test_template_parses_and_is_ready(self):
        owner = get_user_model().objects.create_user(email="tpl-owner@example.org", password="x")
        contest = make_contest(owner)
        parsed = parse(tfi.TEMPLATE_CSV.encode())
        self.assertEqual(len(parsed.rows), 2)
        self.assertEqual([r.status for r in tfi.check_rows(contest, parsed)], ["ready", "ready"])


class ValidatorTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="val-owner@example.org", password="x")
        self.contest = make_contest(self.owner)

    def check(self, *rows):
        return tfi.check_rows(self.contest, parse(csv_bytes(*rows)))

    def only(self, row):
        (result,) = self.check(row)
        return result

    def assert_error(self, row, text):
        result = self.only(row)
        self.assertEqual(result.status, "error", result.notices)
        self.assertTrue(any(text in error for error in result.errors), result.errors)

    def test_ready_row_plan(self):
        result = self.only(good_row(1))
        self.assertEqual(result.status, "ready")
        self.assertEqual(
            result.plan,
            {"team": "new", "pilot": "new", "copilot": None, "aircraft": "new", "club": "new"},
        )
        self.assertEqual(result.data["tracking_data"]["air_speed"], 90.0)
        self.assertEqual(result.data["tracking_data"]["tracking_service"], "traccar")

    def test_defaults(self):
        result = self.only(good_row(1, airspeed="", tracking_device="", tracking_service="", club_country=""))
        data = result.data["tracking_data"]
        self.assertEqual(
            (data["air_speed"], data["tracking_device"], data["tracking_service"]), (70.0, "pilot_app", "traccar")
        )

    def test_required_fields(self):
        self.assert_error(good_row(1, pilot_first_name=""), "first name")
        self.assert_error(good_row(1, pilot_last_name=""), "last name")
        self.assert_error(good_row(1, pilot_email=""), "e-mail is missing")
        self.assert_error(good_row(1, aircraft_registration=""), "registration is missing")
        self.assert_error(good_row(1, club=""), "Club is missing")

    def test_bad_values(self):
        self.assert_error(good_row(1, pilot_email="not-an-address"), "not a valid address")
        self.assert_error(good_row(1, airspeed="fast"), "Airspeed")
        self.assert_error(good_row(1, airspeed="-5"), "Airspeed")
        self.assert_error(good_row(1, airspeed="nan"), "Airspeed")
        self.assert_error(good_row(1, tracking_device="rocket"), "Tracking device")
        self.assert_error(good_row(1, tracking_service="mystery"), "Tracking service")
        self.assert_error(good_row(1, club_country="Atlantis"), "country")
        self.assert_error(good_row(1, aircraft_registration="X" * 21), "too long")

    def test_decimal_comma_and_country_name_and_word_variants(self):
        result = self.only(good_row(1, airspeed='"72,5"', club_country="Norway", tracking_device="either_app"))
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.data["tracking_data"]["air_speed"], 72.5)
        self.assertEqual(result.data["tracking_data"]["tracking_device"], "pilot_app_or_copilot_app")
        self.assertEqual(result.data["club_country"], "NO")

    def test_device_needs_id_and_other_choices_ignore_it(self):
        self.assert_error(good_row(1, tracking_device="device"), "Tracker device id")
        result = self.only(good_row(1, tracking_device="device", tracker_device_id="DEV-1"))
        self.assertEqual(result.data["tracking_data"]["tracker_device_id"], "DEV-1")
        result = self.only(good_row(1, tracking_device="pilot_app", tracker_device_id="DEV-1"))
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.data["tracking_data"]["tracker_device_id"], "")
        self.assertTrue(any("ignored" in notice for notice in result.notices))

    def test_copilot_app_needs_a_copilot(self):
        self.assert_error(good_row(1, tracking_device="copilot_app"), "no co-pilot")
        full = dict(copilot_first_name="Cleo", copilot_last_name="Coe", copilot_email="cleo@example.org")
        self.assertEqual(self.only(good_row(1, tracking_device="copilot_app", **full)).status, "ready")
        self.assertEqual(self.only(good_row(1, tracking_device="either_app")).status, "ready")

    def test_copilot_all_or_none_and_not_the_pilot(self):
        self.assert_error(good_row(1, copilot_first_name="Cleo"), "all three")
        self.assert_error(
            good_row(1, copilot_first_name="C", copilot_last_name="D", copilot_email="bad"), "Co-pilot e-mail"
        )
        self.assert_error(
            good_row(1, copilot_first_name="C", copilot_last_name="D", copilot_email="PIA1@example.org"), "same person"
        )
        result = self.only(good_row(1, copilot_first_name="C", copilot_last_name="D", copilot_email="cleo@example.org"))
        self.assertEqual(result.plan["copilot"], "new")

    def test_duplicate_pilot_and_copilot_inside_the_file(self):
        results = self.check(
            good_row(1),
            good_row(2, pilot_email="PIA1@example.org"),
            good_row(3, copilot_first_name="C", copilot_last_name="D", copilot_email="pia1@example.org"),
            good_row(4),
        )
        self.assertEqual([r.status for r in results], ["ready", "error", "error", "ready"])
        self.assertIn("row 2", results[1].errors[0])

    def test_failed_row_does_not_block_a_later_duplicate(self):
        results = self.check(good_row(1, airspeed="x"), good_row(2, pilot_email="pia1@example.org"))
        self.assertEqual([r.status for r in results], ["error", "ready"])

    def test_existing_person_aircraft_and_club(self):
        Person.objects.create(first_name="Old", last_name="Name", email="pia1@example.org")
        Aeroplane.objects.create(registration="LN-A01", type="Piper", colour="Red")
        Club.objects.create(name="Example Flying Club", country="SE")
        result = self.only(good_row(1))
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.plan["pilot"], "existing")
        self.assertEqual(result.plan["aircraft"], "existing")
        self.assertEqual(result.plan["club"], "existing")
        self.assertTrue(any("name in the file is not applied" in notice for notice in result.notices))

    def test_check_never_reveals_data_of_existing_people(self):
        Person.objects.create(first_name="Hemmelig", last_name="Persson", email="pia1@example.org", phone="+4799999999")
        Person.objects.create(first_name="Skjult", last_name="Kopilot", email="cleo@example.org")
        result = self.only(good_row(1, copilot_first_name="C", copilot_last_name="D", copilot_email="cleo@example.org"))
        text = repr(result.as_dict())
        for secret in ("Hemmelig", "Persson", "99999999", "Skjult", "Kopilot"):
            self.assertNotIn(secret, text)

    def test_pilot_already_in_contest_is_already_registered_not_error(self):
        pilot = Person.objects.create(first_name="Pia", last_name="Reg", email="pia1@example.org")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=pilot),
            aeroplane=Aeroplane.objects.create(registration="LN-OLD"),
            club=Club.objects.create(name="Old Club"),
        )
        ContestTeam.objects.create(contest=self.contest, team=team)
        result = self.only(good_row(1))
        self.assertEqual(result.status, "already_registered")
        self.assertNotIn("Reg", repr(result.as_dict()))

    def test_pilot_as_copilot_elsewhere_and_copilot_already_registered_are_errors(self):
        pilot = Person.objects.create(first_name="Pia", last_name="One", email="pia1@example.org")
        other = Person.objects.create(first_name="Ola", last_name="Two", email="ola@example.org")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=other, member2=pilot),
            aeroplane=Aeroplane.objects.create(registration="LN-OLD"),
            club=Club.objects.create(name="Old Club"),
        )
        ContestTeam.objects.create(contest=self.contest, team=team)
        self.assert_error(good_row(1), "co-pilot in a different team")
        self.assert_error(
            good_row(2, copilot_first_name="O", copilot_last_name="T", copilot_email="ola@example.org"),
            "co-pilot is already registered",
        )

    def test_malicious_cells_are_only_text(self):
        result = self.only(good_row(1, pilot_first_name="=1+1", club="-cmd|' /C calc'!A0", aircraft_type="@x"))
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.data["pilot"]["first_name"], "=1+1")


class EndpointTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(email="ep-owner@example.org", password="x")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.contest = make_contest(self.owner)
        self.viewer = User.objects.create_user(email="ep-viewer@example.org", password="x")
        assign_perm("view_contest", self.viewer, self.contest)
        self.outsider = User.objects.create_user(email="ep-outsider@example.org", password="x")
        self.base = f"/api/v1/contests/{self.contest.pk}"

    def post(self, user, action, content, name="teams.csv", fingerprint=None):
        import hashlib

        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        upload = SimpleUploadedFile(name, content, content_type="text/csv")
        data = {"file": upload}
        if action == "import_teams_file":
            data["fingerprint"] = fingerprint if fingerprint is not None else hashlib.sha256(content).hexdigest()
        return client.post(f"{self.base}/{action}/", data, format="multipart")

    def counts(self):
        return tuple(model.objects.count() for model in (Person, Aeroplane, Club, Crew, Team, ContestTeam))

    def test_permissions(self):
        content = csv_bytes(good_row(1))
        before = self.counts()
        for action in ("check_teams_file", "import_teams_file"):
            self.assertIn(self.post(None, action, content).status_code, (401, 403))
            self.assertIn(self.post(self.outsider, action, content).status_code, (403, 404))
            self.assertEqual(self.post(self.viewer, action, content).status_code, 403)
        client = APIClient()
        client.force_authenticate(self.viewer)
        self.assertEqual(client.get(f"{self.base}/teams_file_template/").status_code, 403)
        self.assertEqual(self.counts(), before)

    def test_manager_gets_template(self):
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.get(f"{self.base}/teams_file_template/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("pilot_first_name", response.content.decode("utf-8-sig"))
        self.assertEqual(len(parse(response.content).rows), 2)

    def test_dry_run_changes_nothing(self):
        before = self.counts()
        response = self.post(self.owner, "check_teams_file", csv_bytes(good_row(1), good_row(2, airspeed="x")))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json()["summary"], {"total": 2, "ready": 1, "imported": 0, "already_registered": 0, "error": 1}
        )
        self.assertEqual(self.counts(), before)

    def test_bad_files_are_400_with_message(self):
        for content in (b"", b"PK\x03\x04abc", b"x,y\n1,2\n"):
            response = self.post(self.owner, "check_teams_file", content)
            self.assertEqual(response.status_code, 400)
            self.assertIn("file", response.json())
        client = APIClient()
        client.force_authenticate(self.owner)
        self.assertEqual(client.post(f"{self.base}/check_teams_file/", {}, format="multipart").status_code, 400)

    def test_import_creates_ready_rows_and_skips_the_rest(self):
        content = csv_bytes(
            good_row(1, copilot_first_name="Cleo", copilot_last_name="Sample", copilot_email="cleo@example.org"),
            good_row(2, airspeed="x"),
            good_row(3, tracking_device="device", tracker_device_id="DEV-3"),
        )
        response = self.post(self.owner, "import_teams_file", content)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["summary"]["imported"], 2)
        self.assertEqual(body["summary"]["error"], 1)
        self.assertEqual([row["status"] for row in body["rows"]], ["imported", "error", "imported"])
        self.assertEqual(ContestTeam.objects.filter(contest=self.contest).count(), 2)
        team = ContestTeam.objects.get(contest=self.contest, team__crew__member1__email="pia1@example.org")
        self.assertEqual(team.air_speed, 90)
        self.assertEqual(team.tracking_service, "traccar")
        self.assertEqual(team.team.crew.member2.email, "cleo@example.org")
        self.assertEqual(team.team.club.country, "NO")
        device_team = ContestTeam.objects.get(contest=self.contest, team__crew__member1__email="pia3@example.org")
        self.assertEqual((device_team.tracking_device, device_team.tracker_device_id), ("device", "DEV-3"))
        self.assertTrue(Person.objects.get(email="pia1@example.org").validated)

    def test_import_existing_records_are_not_changed(self):
        Person.objects.create(first_name="Keep", last_name="Me", email="pia1@example.org")
        Aeroplane.objects.create(registration="LN-A01", type="Piper", colour="Red")
        Club.objects.create(name="Example Flying Club", country="SE")
        response = self.post(self.owner, "import_teams_file", csv_bytes(good_row(1)))
        self.assertEqual(response.json()["summary"]["imported"], 1)
        person = Person.objects.get(email="pia1@example.org")
        self.assertEqual((person.first_name, person.last_name), ("Keep", "Me"))
        aeroplane = Aeroplane.objects.get(registration="LN-A01")
        self.assertEqual((aeroplane.type, aeroplane.colour), ("Piper", "Red"))
        self.assertEqual(Club.objects.get(name="Example Flying Club").country, "SE")
        self.assertEqual(Person.objects.filter(email__iexact="pia1@example.org").count(), 1)

    def test_import_with_no_ready_row_is_refused(self):
        before = self.counts()
        response = self.post(self.owner, "import_teams_file", csv_bytes(good_row(1, airspeed="x")))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.counts(), before)

    def test_check_returns_a_fingerprint_and_import_requires_the_same_file(self):
        import hashlib

        content = csv_bytes(good_row(1))
        digest = hashlib.sha256(content).hexdigest()
        self.assertEqual(self.post(self.owner, "check_teams_file", content).json()["fingerprint"], digest)
        before = self.counts()
        other = self.post(self.owner, "import_teams_file", csv_bytes(good_row(2)), fingerprint=digest)
        self.assertEqual(other.status_code, 409)
        self.assertIn("not the file that was checked", other.json()["file"])
        self.assertEqual(self.post(self.owner, "import_teams_file", content, fingerprint="").status_code, 400)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.post(self.owner, "import_teams_file", content, fingerprint=digest).status_code, 200)

    def test_readiness_is_evaluated_once_for_the_import(self):
        content = csv_bytes(good_row(1))
        real = tfi.check_rows
        calls = []

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        with mock.patch("display.services.team_file_import.check_rows", side_effect=counting):
            self.assertEqual(self.post(self.owner, "import_teams_file", content).status_code, 200)
        self.assertEqual(len(calls), 1)

    def test_reimport_duplicates_nothing(self):
        content = csv_bytes(good_row(1), good_row(2))
        self.assertEqual(self.post(self.owner, "import_teams_file", content).json()["summary"]["imported"], 2)
        after_first = self.counts()
        # Nothing ready any more: refused, but a file with one new row reports the old ones as already registered
        self.assertEqual(self.post(self.owner, "import_teams_file", content).status_code, 400)
        response = self.post(self.owner, "import_teams_file", csv_bytes(good_row(1), good_row(2), good_row(3)))
        summary = response.json()["summary"]
        self.assertEqual((summary["imported"], summary["already_registered"], summary["error"]), (1, 2, 0))
        self.assertEqual(self.counts()[5], after_first[5] + 1)
        check = self.post(self.owner, "check_teams_file", content).json()
        self.assertEqual(check["summary"]["already_registered"], 2)

    def test_one_failing_team_does_not_undo_the_others(self):
        from display.serialisers import _resolve_team_member as real

        def flaky(data, **kwargs):
            if data.get("email") == "pia2@example.org":
                raise RuntimeError("tracking service unreachable")
            return real(data, **kwargs)

        with mock.patch("display.serialisers._resolve_team_member", side_effect=flaky):
            response = self.post(self.owner, "import_teams_file", csv_bytes(good_row(1), good_row(2), good_row(3)))
        self.assertEqual(response.status_code, 200)
        rows = response.json()["rows"]
        self.assertEqual([row["status"] for row in rows], ["imported", "error", "imported"])
        self.assertIn("tracking service", rows[1]["errors"][0])
        self.assertEqual(ContestTeam.objects.filter(contest=self.contest).count(), 2)
        self.assertFalse(Person.objects.filter(email="pia2@example.org").exists())
        self.assertFalse(Aeroplane.objects.filter(registration="LN-A02").exists())

    def test_failure_after_the_person_was_created_rolls_the_row_back(self):
        with mock.patch(
            "display.services.team_registration.commit_team_registration", side_effect=RuntimeError("boom")
        ):
            response = self.post(self.owner, "import_teams_file", csv_bytes(good_row(1)))
        self.assertEqual(response.json()["rows"][0]["status"], "error")
        self.assertFalse(Person.objects.filter(email="pia1@example.org").exists())
        self.assertFalse(Club.objects.filter(name="Example Flying Club").exists())
