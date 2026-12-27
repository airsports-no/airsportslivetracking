"""Seed data for the tutorial videos and the advertisement footage (the `seed_tutorial_data` command).

It makes two contests for an existing user, the same every time:

* TUTORIAL_CONTEST_NAME ("Starmoen Training Day"): an empty contest with a few fictional teams registered, for tutorials that add tasks to it.
* DEMO_CONTEST_NAME ("Starmoen Open"): one legacy precision task on a route near Hamar with N fictional pilots whose generated flights are
  scored by the real calculators, so that its live map shows a field of aircraft and a leaderboard with a spread, and
  replays.

How the command recognises what it made (nothing is added to any model): a contest is the command's own when its
`contest_website` is `MARKER_PREFIX + <owner id>/tutorial` or `/demo` (an address that cannot exist); the name is free
(the two defaults, or what --tutorial-contest-name / --demo-contest-name give). Contest names are unique in the application:
when the wanted name is taken by a contest the command did not make for the owner, the owner's contest gets the name followed
by " (owner e-mail)"; when that is taken as well the command refuses to run before changing anything. Persons are its own
when their e-mail address is `demo-pilot-<owner id>-NN@demo.invalid` or `tutorial-team-<owner id>-N@demo.invalid`,
aeroplanes when the registration is `LN-DM<owner id>-n` or `LN-TT<owner id>-n` (a digit never appears in a real Norwegian
registration). Everything is per owner: two owners each have a set, and the reset of one never touches the other's. The
route, the editable route and the scorecard copy of the task belong to the task of the marked contest.

The fictional pilots have playful names (PILOT_NAMES) and generated profile pictures (display/services/tutorial_avatar.py); nothing
recognises them by name.

Where it runs: in the web container, in one process. The flights are scored in this process (score_flight), so it ends
with everything scored and needs no Celery worker (it needs Redis, as every scoring does). Traccar is not used: the
pilots are made without devices (the way test flight pilots are) by replacing the Traccar client for the length of the
run, and nothing in the database refers to a device.
"""

import datetime
import logging
import random
import re
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import ProtectedError
from django.test.utils import override_settings
from guardian.models import UserObjectPermission
from guardian.shortcuts import assign_perm

from display.models import (
    Aeroplane,
    Contest,
    ContestTeam,
    ContestantTrack,
    Contestant,
    Crew,
    EditableRoute,
    MyUser,
    NavigationTask,
    Person,
    Scorecard,
    Team,
)
from display.services.capacity_enforcement import assert_can_add_navigation_task, assert_can_register_team
from display.services.contestant_persistence import create_contestant_with_related_state
from display.services.route_geojson import precision_route_geojson
from display.services.synthetic_flight import Deviation, LateralOffset, MissGate, ProcedureTurn, SkipGate, TimeOffset
from display.services.synthetic_flight_choices import score_flight, synthetic_flight_for
from display.templatetags.frontend_urls import fe_url
from display.utilities.tracking_definitions import TRACKING_PILOT, TrackingService

logger = logging.getLogger(__name__)

TUTORIAL_CONTEST_NAME = "Starmoen Training Day"
DEMO_CONTEST_NAME = "Starmoen Open"
APP_CONTEST_NAME = "Starmoen Club Day"  # the tutorial account's own flights (tutorial_app_flights), never in the demonstration contest
KIND_TUTORIAL = "tutorial"
KIND_DEMO = "demo"
KIND_APP = "app"
KIND_CLUB = "club"
# A small local club with a flight open for registration today (tutorial_app_flights --open-club-flight), the account's to book
CLUB_CONTEST_NAME = "Starmoen Flying Club"
CLUB_NAME = "Starmoen Flying Club"
# An address that cannot exist and names the owner: it says that the command made the contest for that owner
MARKER_PREFIX = "https://seed.tutorial-data.invalid/"
DEMO_ROUTE_NAME = "Starmoen Open route"
DEMO_TASK_NAME = "Precision navigation"
SCORECARD_SHORTCUT = "FAI Precision no procedure turns"

EMAIL_DOMAIN = "demo.invalid"
# Contest names are unique in the application, and persons' e-mail addresses and aeroplanes' registrations are too: every
# one of them carries the primary key of the owner, so that two owners can each have a set of their own.
PILOT_EMAIL = "demo-pilot-{owner}-{number:02d}@" + EMAIL_DOMAIN
TEAM_EMAIL = "tutorial-team-{owner}-{number}@" + EMAIL_DOMAIN
OWN_EMAIL = re.compile(r"^(demo-pilot-\d+-\d{2}|tutorial-team-\d+-\d)@" + re.escape(EMAIL_DOMAIN) + "$", re.IGNORECASE)
OWN_REGISTRATION = re.compile(r"^LN-(DM|TT|TP)\d+-\d+(-\d+)?$")

TIME_ZONE = "Europe/Oslo"
AREA = (60.8, 11.1)  # Hamar / Starmoen
LOCATION = f"{AREA[0]},{AREA[1]}"
COUNTRY = "NO"

DEFAULT_FLIGHTS = 10
MAXIMUM_FLIGHTS = 30
DEFAULT_SEED = 1
TAKE_OFF_HOUR = 10  # local time of the first take-off
# The flights are scored from a track that is in the past: the last of them has to be over (with a margin) before now
FINISHED_BY_MINUTES_AFTER_TAKE_OFF = 75
MARGIN_BEFORE_NOW = datetime.timedelta(minutes=15)
TRACKER_START_MINUTES_BEFORE_TAKE_OFF = 10
AIR_SPEEDS_KT = (70, 75, 80, 85, 90, 95, 100, 105, 110)
# The take-offs follow each other 3, 4 or 5 minutes apart unless --spacing-seconds says otherwise. Contestants are placed
# directly (schedule_locked, the scheduler of the website is not involved), each with a tracker window and a score of their
# own, so nothing stops them taking off seconds apart; what limits it is the picture: at 90 kt a pilot covers 46 m a second,
# and the markers of aircraft less than about 5 seconds apart lie on top of each other on the live map.
DEFAULT_SPACING_SECONDS = (180, 300)
MINIMUM_SPACING_SECONDS = 5
MAXIMUM_SPACING_SECONDS = 1800

# The route: SP, six turn points, FP (seven legs); (bearing in degrees, length in metres) of each leg, with turns of 40 to
# 100 degrees and legs of 4.5 to 9.5 km. Two hidden gates, on the second leg (40 %) and the fourth (55 %).
ROUTE_LEGS = ((40.0, 8000.0), (110.0, 5000.0), (190.0, 9500.0), (150.0, 4500.0), (250.0, 7000.0), (330.0, 6000.0), (20.0, 8000.0))
HIDDEN_GATES = {1: (0.4,), 3: (0.55,)}
TIMED_GATES = ("TP1", "TP2", "TP3", "TP4", "TP5", "TP6", "FP")
HIDDEN_GATE_NAMES = ("HG1", "HG2")

# Fictional pilots, in the order they fly: obviously made up, with flair, and short (the live map's label and the side panel
# show "{first} {last}" and cut it at about 18 characters). The first is the tutorial account's own (tutorial_account's
# default name), so that the pilot "Ace Demo" of a flown task and the account that is logged in are the same name.
# Nothing recognises a person by the name: the e-mail address does (PILOT_EMAIL, TEAM_EMAIL).
PILOT_NAMES = (
    ("Ace", "Demo"),
    ("Chuck", "the Pilot"),
    ("Wanda", "Windsock"),
    ("Captain", "Crosswind"),
    ("Baron", "von Flaps"),
    ("Stella", "Stall"),
    ("Nils", "Navigator"),
    ("Polly", "Pitot"),
    ("Gus", "Gyroscope"),
    ("Misty", "Mistral"),
    ("Major", "Tailwind"),
    ("Penny", "Propeller"),
    ("Ziggy", "Zephyr"),
    ("Otto", "Autopilot"),
    ("Lady", "Liftoff"),
    ("Barnaby", "Biplane"),
    ("Flo", "Flightplan"),
    ("Dizzy", "Dihedral"),
    ("Hugo", "Headwind"),
    ("Sunny", "Skylark"),
    ("Professor", "Pitch"),
    ("Tilly", "Thermal"),
    ("Rusty", "Rudder"),
    ("Nelly", "Nimbus"),
    ("Rocky", "Runway"),
    ("Vera", "Vortex"),
    ("Tessa", "Taxiway"),
    ("Hector", "Hangar"),
    ("Lucky", "Landing"),
    ("Quincy", "Quickturn"),
)
# The demonstration contest's field: the same names in the same order, except that the first is not the account's own (a ranking
# in which the logged-in account's name appears as another pilot is confusing). tutorial_flights keeps PILOT_NAMES.
DEMONSTRATION_PILOT_NAMES = (("Skipper", "Slipstream"),) + PILOT_NAMES[1:]
TEAM_NAMES = (("Trixie", "Trainee"), ("Tobias", "Touchdown"), ("Tilda", "Tailwheel"), ("Teddy", "Taxiway"))

ROLE_CLEAN = "clean"
ROLE_TYPICAL = "typical"
ROLE_MISSED_GATE = "missed gate"
ROLE_WIDE_TURN = "wide turn"


class SeedError(Exception):
    """The seeding cannot be done; the message is for the person who ran the command."""


@dataclass
class SeededFlight:
    contestant_id: int
    number: int
    name: str
    registration: str
    air_speed: float
    takeoff_time: datetime.datetime
    role: str
    deviations: list[str]
    score: Optional[float] = None
    positions: int = 0


@dataclass
class SeedResult:
    owner: str
    removed: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    tutorial_contest: Optional[Contest] = None
    demo_contest: Optional[Contest] = None
    demo_task: Optional[NavigationTask] = None
    flights: list[SeededFlight] = field(default_factory=list)
    flight_day: Optional[datetime.date] = None
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0
    scoring_seconds: float = 0.0
    busy: Optional[dict] = None

    @property
    def live_map_path(self) -> Optional[str]:
        if self.demo_task is None:
            return None
        return fe_url("COMPETITION_MAP_DETAIL", contestId=self.demo_contest.pk, navigationTaskId=self.demo_task.pk)

    def as_dict(self) -> dict:
        """What a script needs: ids and names of the contests and the task, the live map path (and with the replay query),
        and the contestants with ids, names and scores."""
        return {
            "owner": self.owner,
            "tutorial_contest": {"id": self.tutorial_contest.pk, "name": self.tutorial_contest.name},
            "demo_contest": {"id": self.demo_contest.pk, "name": self.demo_contest.name} if self.demo_contest else None,
            "task": {"id": self.demo_task.pk, "name": self.demo_task.name} if self.demo_task else None,
            "live_map_path": self.live_map_path,
            "replay_path": self.replay_path,
            "busy_window": self.busy,
            "replay_path_busy": self.replay_path_busy,
            "flight_day": self.flight_day.isoformat() if self.flight_day else None,
            "contestants": [
                {
                    "id": flight.contestant_id,
                    "number": flight.number,
                    "name": flight.name,
                    "registration": flight.registration,
                    "air_speed_kt": flight.air_speed,
                    "score": flight.score,
                }
                for flight in self.flights
            ],
        }

    @property
    def replay_path(self) -> Optional[str]:
        path = self.live_map_path
        return f"{path}?mode=playback&autoplay=true" if path else None

    @property
    def replay_path_busy(self) -> Optional[str]:
        """The replay address that starts where most of the field is airborne (busy_window), None when there is no such time."""
        return replay_path_at(self.replay_path, self.busy)


def parse_spacing(text: Optional[str]) -> Optional[tuple[int, int]]:
    """The take-off spacing of `--spacing-seconds MIN[-MAX]` in seconds ("45" or "30-60"), None for the default (3, 4 or 5
    minutes). Raises SeedError, in words, for anything else."""
    if text is None or str(text).strip() == "":
        return None
    match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", str(text))
    if match is None:
        raise SeedError(f"--spacing-seconds must be a number of seconds or a range such as 30-60, not {text!r}.")
    low = int(match.group(1))
    high = int(match.group(2)) if match.group(2) is not None else low
    if low > high:
        raise SeedError(f"--spacing-seconds {text}: the first number is larger than the second.")
    if low < MINIMUM_SPACING_SECONDS or high > MAXIMUM_SPACING_SECONDS:
        raise SeedError(
            f"--spacing-seconds must be between {MINIMUM_SPACING_SECONDS} and {MAXIMUM_SPACING_SECONDS} seconds "
            "(closer than that the aircraft lie on top of each other on the map)."
        )
    return low, high


def busy_window(flights: Sequence[SeededFlight]) -> Optional[dict]:
    """The time in which most of the field is in the air together, from the positions the flights have in the database: from
    the moment the next-to-last pilot has taken off (all but one when there are two or more, else the only one) to the moment
    the first pilot is done. None when there is no such time (the take-offs are so far apart that the first pilot has landed
    before most have started). A script can start the replay there (`replay_path_at`)."""
    from django.db.models import Max, Min

    from display.models import ContestantReceivedPosition

    ids = [flight.contestant_id for flight in flights]
    spans = list(
        ContestantReceivedPosition.objects.filter(contestant_id__in=ids)
        .values("contestant_id")
        .annotate(first=Min("time"), last=Max("time"))
    )
    if len(spans) < len(ids) or not spans:
        return None
    starts = sorted(span["first"] for span in spans)
    ends = sorted(span["last"] for span in spans)
    wanted = max(1, len(spans) - 1)
    start, end = starts[wanted - 1], ends[0]
    if start >= end:
        return None
    return {
        "start": start.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "end": end.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "seconds": int((end - start).total_seconds()),
        "airborne": wanted,
        "pilots": len(spans),
    }


def replay_path_at(replay_path: Optional[str], busy: Optional[dict]) -> Optional[str]:
    """The replay address starting at the busy window (the live map reads `time=` as the instant to start from), else None."""
    if not replay_path or not busy:
        return None
    return f"{replay_path}&time={busy['start']}"


# ---------------------------------------------------------------------------------------------------------------------
# What runs around the seeding
# ---------------------------------------------------------------------------------------------------------------------


@contextmanager
def seeding_environment():
    """Traccar is replaced (the persons and contestants are made without devices, and nothing is sent to it) and the
    contestant limit is audited, not enforced, for this process only. The server's own setting is not touched: a limit that
    would stop the fictional pilots from being scored in this contest must not decide whether the demonstration exists,
    and the pilots are no real users (they are never given a token, and the demonstration contest has none to spend)."""
    from utilities.mock_utilities import TraccarMock

    with ExitStack() as stack:
        for target in (
            "display.models.contestant.get_traccar_instance",
            "display.signals.get_traccar_instance",
            "display.calculators.contestant_processor.get_traccar_instance",
        ):
            stack.enter_context(patch(target, return_value=TraccarMock))
        stack.enter_context(override_settings(ACCESS_ENFORCEMENT_MODE="audit"))
        yield


# ---------------------------------------------------------------------------------------------------------------------
# Recognising what the command made, and removing it
# ---------------------------------------------------------------------------------------------------------------------


def _marker(owner: MyUser, kind: str) -> str:
    return f"{MARKER_PREFIX}{owner.pk}/{kind}"


def _own_contests(owner: MyUser) -> list[Contest]:
    """The contests the command made for [owner] (the marker names the owner and the kind; the name is free)."""
    return list(
        Contest.objects.filter(contest_website__in=[_marker(owner, kind) for kind in (KIND_TUTORIAL, KIND_DEMO, KIND_APP, KIND_CLUB)])
    )


def _own_contest(owner: MyUser, kind: str) -> Optional[Contest]:
    return Contest.objects.filter(contest_website=_marker(owner, kind)).first()


def _contest_name(owner: MyUser, kind: str, base: str) -> str:
    """The name for [owner]'s contest of [kind]: the owner's own contest keeps its name; else [base] when it is free, else
    [base] with the owner's e-mail address after it, since a contest name can be used once in the application. A contest of
    that name that the command did not make for the owner is never touched: when both are taken, nothing is changed."""
    existing = _own_contest(owner, kind)
    if existing is not None:
        return existing.name
    for name in (base, f"{base} ({owner.email})"[:100]):
        if not Contest.objects.filter(name=name).exists():
            return name
    raise SeedError(
        f"Contests called {base!r} exist that this command did not make for {owner.email}, and contest names are unique. "
        "Nothing was changed. Rename or delete them first (the command never touches a contest it did not make)."
    )


def _own_persons(owner: MyUser, kind: str = ""):
    """The persons the command made for [owner] (the pilots, `demo-pilot-`, or the teams, `tutorial-team-`, when [kind] is given)."""
    prefixes = [f"{kind or name}-{owner.pk}-" for name in ("demo-pilot", "tutorial-team")]
    return [
        person
        for person in Person.objects.filter(email__iendswith="@" + EMAIL_DOMAIN)
        if OWN_EMAIL.match(person.email) and person.email.lower().startswith(tuple(prefixes))
    ]


def _delete_object_permissions(instance):
    from django.contrib.contenttypes.models import ContentType

    UserObjectPermission.objects.filter(
        content_type=ContentType.objects.get_for_model(instance), object_pk=str(instance.pk)
    ).delete()


def _remove_contest(contest: Contest) -> str:
    """The contest with its tasks (as the website deletes it), and the route, scorecard copy and editable route of the tasks."""
    routes, scorecards, editable_routes = [], [], []
    for task in contest.navigationtask_set.select_related("route", "scorecard", "editable_route"):
        routes.append(task.route)
        if task.scorecard is not None and task.scorecard.pk != task.original_scorecard_id:
            scorecards.append(task.scorecard)
        if task.editable_route is not None:
            editable_routes.append(task.editable_route)
    label = f"contest {contest.name!r} (id {contest.pk})"
    _delete_object_permissions(contest)
    contest.delete()
    for route in routes:
        _delete_object_permissions(route)
        route.delete()
    for scorecard in scorecards:
        scorecard.delete()
    for editable_route in editable_routes:
        _delete_object_permissions(editable_route)
        editable_route.delete()
    return label


def remove_person(person: Person) -> bool:
    """One fictional person with their crews, teams (and so the contestants and contest registrations of those) and
    aeroplanes. False when something that is not the person's own refers to them and nothing could be removed."""
    try:
        for crew in list(Crew.objects.filter(member1=person)) + list(Crew.objects.filter(member2=person)):
            for team in Team.objects.filter(crew=crew):
                aeroplane = team.aeroplane
                team.delete()
                if OWN_REGISTRATION.match(aeroplane.registration) and not Team.objects.filter(aeroplane=aeroplane).exists():
                    aeroplane.delete()
            crew.delete()
        person.delete()
    except ProtectedError:
        return False
    return True


def _remove_persons(owner: MyUser, kind: str = "") -> int:
    """The persons the command made, with their crews, teams and aeroplanes. Returns how many were left because something
    the command did not make refers to them."""
    return sum(1 for person in _own_persons(owner, kind) if not remove_person(person))


def remove_seeded_data(owner: MyUser) -> list[str]:
    """Deletes what the command made for [owner] (see the module text) and nothing else. Returns what was removed, in words."""
    removed = [_remove_contest(contest) for contest in _own_contests(owner)]
    from display.services.tutorial_app_flights import remove_orphaned_account_teams

    orphans = remove_orphaned_account_teams(owner)  # the account's flights' teams of the contest that has just gone
    if orphans:
        removed.append(f"{orphans} team(s) of the account's own flights")
    left = _remove_persons(owner)
    from display.services.tutorial_app_flights import remove_unused_club

    if remove_unused_club():
        removed.append(f"the club {CLUB_NAME!r}")
    removed.append(
        "the fictional persons, teams and aeroplanes"
        if not left
        else f"the fictional persons ({left} left: something else refers to them)"
    )
    return removed


# ---------------------------------------------------------------------------------------------------------------------
# Making
# ---------------------------------------------------------------------------------------------------------------------


def _local_as_utc(day: datetime.date, hour: int, minute: int = 0) -> datetime.datetime:
    """The wall-clock time on [day] labelled UTC: what the contest form posts. Contest.initialise replaces the label by the
    contest's time zone."""
    return datetime.datetime(day.year, day.month, day.day, hour, minute, tzinfo=datetime.timezone.utc)


def _new_contest(owner: MyUser, kind: str, base: str, day: datetime.date, first_hour: int, last_hour: int) -> Contest:
    """A contest the way the website's contest form makes it (ContestCreateView.form_valid): the owner gets the same rights."""
    contest = Contest(
        name=_contest_name(owner, kind, base),
        time_zone=ZoneInfo(TIME_ZONE),
        location=LOCATION,
        start_time=_local_as_utc(day, first_hour),
        finish_time=_local_as_utc(day, last_hour),
        contest_website=_marker(owner, kind),
        country=COUNTRY,
    )
    contest.initialise(owner)
    return contest


def new_pilot_team(
    email: str, first_name: str, last_name: str, registration: str, picture: bool = False, names: Sequence = PILOT_NAMES
) -> Team:
    """A person, crew, aeroplane and team. [picture]: the person gets the generated avatar of the name (tutorial_avatar)."""
    person = Person.objects.create(first_name=first_name, last_name=last_name, email=email, country=COUNTRY)
    if picture:
        try:
            from display.services.tutorial_avatar import give_pilot_picture

            give_pilot_picture(person, tuple(names))
        except Exception:  # a picture is decoration: storage that cannot be written to must not stop the seeding
            logger.warning("Could not give %s a generated picture", person, exc_info=True)
    crew = Crew.objects.create(member1=person)
    aeroplane = Aeroplane.objects.create(registration=registration)
    return Team.objects.create(crew=crew, aeroplane=aeroplane)


def _make_tutorial_contest(owner: MyUser, day: datetime.date, name: str) -> Contest:
    with transaction.atomic():
        contest = _new_contest(owner, KIND_TUTORIAL, name, day, 8, 18)
        for index, (first, last) in enumerate(TEAM_NAMES, start=1):
            team = new_pilot_team(TEAM_EMAIL.format(owner=owner.pk, number=index), first, last, f"LN-TT{owner.pk}-{index}")
            assert_can_register_team(contest, team)
            ContestTeam.objects.create(contest=contest, team=team, air_speed=75.0 + 5 * index, tracking_device=TRACKING_PILOT)
    return contest


def _demo_route_geojson() -> dict:
    # The route editor's feature collection (SP, TP1..TP6, FP, two hidden gates): the builder the tests of the synthetic
    # flights use, and it writes exactly what the editor saves
    return precision_route_geojson(start=AREA, legs=ROUTE_LEGS, hidden_gates=HIDDEN_GATES)


def _scorecard() -> Scorecard:
    scorecard = Scorecard.get_originals().filter(shortcut_name=SCORECARD_SHORTCUT).first()
    if scorecard is None:
        from display.default_scorecards.create_scorecards import create_scorecards

        # The default scorecards, as `createdefaultscores` makes them: only when the one needed is not there
        create_scorecards()
        scorecard = Scorecard.get_originals().get(shortcut_name=SCORECARD_SHORTCUT)
    return scorecard


def _make_demo_task(
    owner: MyUser,
    contest: Contest,
    first_take_off: datetime.datetime,
    last_finish: datetime.datetime,
    route_name: str = DEMO_ROUTE_NAME,
    task_name: str = DEMO_TASK_NAME,
    allow_self_management: bool = False,
):
    """The task as the website's task creation makes it (NavigationTaskSerialiser.create)."""
    scorecard = _scorecard()
    with transaction.atomic():
        editable_route = EditableRoute.objects.create(name=route_name, route=_demo_route_geojson())
        for permission in ("change_editableroute", "delete_editableroute", "view_editableroute"):
            assign_perm(f"display.{permission}", owner, editable_route)
        assert_can_add_navigation_task(contest, task_subtype=None, user=owner)
        route = editable_route.create_route(scorecard.calculator, scorecard, None, None, task_subtype=None)
        for permission in ("view_route", "delete_route", "change_route"):
            assign_perm(f"display.{permission}", owner, route)
        return NavigationTask.create(
            name=task_name,
            allow_self_management=allow_self_management,
            contest=contest,
            route=route,
            editable_route=editable_route,
            original_scorecard=scorecard,
            start_time=first_take_off - datetime.timedelta(minutes=TRACKER_START_MINUTES_BEFORE_TAKE_OFF),
            finish_time=last_finish,
            is_public=False,
        )


# ---------------------------------------------------------------------------------------------------------------------
# The flights
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class Plan:
    """What one pilot is scheduled for and how the flight is flown."""

    first_name: str
    last_name: str
    air_speed: float
    seconds_after_first: int
    role: str
    deviations: list[Deviation]
    # What else is chosen for the flight, in words (a circle's radius, a short airborne time, ...): the errors of the task
    # families whose errors are not deviations of gates (tutorial_flights)
    extra: list[str] = field(default_factory=list)

    @property
    def minutes_after_first(self) -> float:
        return self.seconds_after_first / 60


def describe_deviation(deviation: Deviation) -> str:
    if isinstance(deviation, TimeOffset):
        return f"{deviation.gate} {deviation.seconds:+g} s"
    if isinstance(deviation, MissGate):
        return f"{deviation.gate} missed"
    if isinstance(deviation, LateralOffset):
        return f"{deviation.gate} {deviation.metres:+g} m to the side"
    if isinstance(deviation, SkipGate):
        return f"{deviation.gate} skipped"
    if isinstance(deviation, ProcedureTurn):
        return f"{deviation.gate} procedure turn"
    return repr(deviation)


def _time_offsets(
    rng: random.Random, count: int, low: int, high: int, avoid=(), timed: Sequence[str] = TIMED_GATES
) -> list[Deviation]:
    candidates = [gate for gate in timed if gate not in avoid]
    gates = rng.sample(candidates, min(count, len(candidates)))
    return [TimeOffset(gate, rng.choice((-1, 1)) * rng.randint(low, high)) for gate in gates]


def role_deviations(
    rng: random.Random,
    role: str,
    clean_seen: int,
    timed: Sequence[str] = TIMED_GATES,
    miss_candidates: Sequence[str] = HIDDEN_GATE_NAMES + ("TP2", "TP5"),
    wide_candidates: Sequence[str] = ("TP3", "TP4"),
    wide_metres: float = 700.0,
) -> list[Deviation]:
    """The errors of one flight of [role] (the recipe of make_plans), on the gates of [timed] (the names of the gates of the
    route; the defaults are those of the demonstration route). [clean_seen]: how many clean flights came before this one."""
    if role == ROLE_CLEAN:
        return [] if clean_seen == 0 else _time_offsets(rng, 1, 1, 2, timed=timed)
    if role == ROLE_TYPICAL:
        return _time_offsets(rng, rng.choice((3, 4)), 3, 9, timed=timed)
    if role == ROLE_MISSED_GATE:
        gate = rng.choice(miss_candidates)
        return _time_offsets(rng, 2, 2, 5, avoid=(gate,), timed=timed) + [MissGate(gate)]
    gate = rng.choice(wide_candidates)
    return _time_offsets(rng, 2, 2, 5, avoid=(gate,), timed=timed) + [LateralOffset(gate, wide_metres)]


def make_plans(
    flights: int, seed: int, spacing: Optional[tuple[int, int]] = None, names: Sequence = PILOT_NAMES
) -> list[Plan]:
    """Who flies how, from the seed alone. The recipe (the same seed gives the same field):

    * Roles: one flight in five is clean (at least one), a clean flight crosses every gate on time, except that all but the
      first have a single gate 1 or 2 s off (inside the tolerance). From four flights one has a missed gate (a hidden
      gate or a turn point passed just outside the end of its gate line, after two small timing errors), from eight one
      more has a wide turn (a turn point flown 700 m to the side, which is inside the gate, after two timing errors).
      The others are typical: timing errors of 3 to 9 seconds, early or late, at three or four of the seven timed gates.
    * The roles are shuffled over the pilots, the pilots' names go in the order of [names] (PILOT_NAMES), and the air speeds are the
      speeds of AIR_SPEEDS_KT in a shuffled order (repeated when there are more pilots than speeds).
    * Take-offs are three, four or five minutes after the previous one, so the field is spread along the route; with
      [spacing] (low, high seconds: see parse_spacing) a number of seconds in that range after the previous one, drawn from a
      generator of its own, so that the errors of the pilots are the same whatever the spacing. A close spacing makes the
      replay busy from early on (see busy_window).
    """
    rng = random.Random(seed)
    clean = max(1, flights // 5)
    missed = 0 if flights < 4 else 1
    wide = 0 if flights < 8 else 1
    roles = [ROLE_CLEAN] * clean + [ROLE_MISSED_GATE] * missed + [ROLE_WIDE_TURN] * wide
    roles += [ROLE_TYPICAL] * (flights - len(roles))
    rng.shuffle(roles)
    speeds = []
    while len(speeds) < flights:
        block = list(AIR_SPEEDS_KT)
        rng.shuffle(block)
        speeds += block
    spacing_rng = random.Random(seed + 7919)
    plans, offset, clean_seen = [], 0, 0
    for index, role in enumerate(roles):
        deviations = role_deviations(rng, role, clean_seen)
        clean_seen += role == ROLE_CLEAN
        if index < len(names):
            first, last = names[index]
        else:
            first, last = f"Pilot {index + 1}", "Demo"
        plans.append(Plan(first, last, float(speeds[index]), offset, role, deviations))
        minutes = rng.choice((3, 4, 5))  # always drawn: the errors of the pilots after this one do not depend on the spacing
        offset += 60 * minutes if spacing is None else spacing_rng.randint(*spacing)
    return plans


def flight_day(requested: datetime.date, plans: list[Plan], now: Optional[datetime.datetime] = None) -> datetime.date:
    """The day the flights are scheduled on: [requested] when the last of them is over by now (with a margin), else the
    day before (a flight ahead of the clock cannot be scored)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    zone = ZoneInfo(TIME_ZONE)
    last = max(plan.seconds_after_first for plan in plans)
    end = datetime.datetime(requested.year, requested.month, requested.day, TAKE_OFF_HOUR, tzinfo=zone) + datetime.timedelta(
        seconds=last, minutes=FINISHED_BY_MINUTES_AFTER_TAKE_OFF
    )
    return requested if end + MARGIN_BEFORE_NOW <= now else requested - datetime.timedelta(days=1)


def _make_demo_contest(
    owner: MyUser,
    requested_day: datetime.date,
    flights: int,
    seed: int,
    result: SeedResult,
    name: str,
    spacing: Optional[tuple[int, int]] = None,
):
    plans = make_plans(flights, seed, spacing, DEMONSTRATION_PILOT_NAMES)
    day = flight_day(requested_day, plans)
    if day != requested_day:
        result.notes.append(
            f"The flights are on {day} (the day before {requested_day}): they are scored from tracks that must be in the "
            "past, and the last of them would not have ended yet on the day asked for."
        )
    result.flight_day = day
    zone = ZoneInfo(TIME_ZONE)
    first_take_off = datetime.datetime(day.year, day.month, day.day, TAKE_OFF_HOUR, tzinfo=zone)
    last_finish = first_take_off + datetime.timedelta(
        seconds=max(plan.seconds_after_first for plan in plans), minutes=FINISHED_BY_MINUTES_AFTER_TAKE_OFF
    )
    with transaction.atomic():
        contest = _new_contest(owner, KIND_DEMO, name, day, 6, 20)
        task = _make_demo_task(owner, contest, first_take_off, last_finish)
        contestants = create_pilot_contestants(
            task,
            plans,
            first_take_off,
            email=lambda number: PILOT_EMAIL.format(owner=owner.pk, number=number),
            registration=lambda number: f"LN-DM{owner.pk}-{number}",
            names=DEMONSTRATION_PILOT_NAMES,
        )
    result.demo_contest, result.demo_task = contest, task
    result.flights, result.scoring_seconds = fly_and_score(contestants, seed)


def create_pilot_contestants(
    task: NavigationTask,
    plans: Sequence[Plan],
    first_take_off: datetime.datetime,
    *,
    email: Callable[[int], str],
    registration: Callable[[int], str],
    first_number: int = 1,
    names: Sequence = PILOT_NAMES,
) -> list[tuple[Contestant, Plan, Team]]:
    """A fictional pilot (person, crew, aeroplane, team) and a contestant of [task] for each of [plans], the way the website's
    contestant form makes them: take-offs [plan.seconds_after_first] after [first_take_off], numbered from [first_number].
    [email] and [registration] give the pilot's e-mail address and the aeroplane's registration from the contestant's number.
    The caller decides what to do in one transaction."""
    contestants = []
    for number, plan in enumerate(plans, start=first_number):
        team = new_pilot_team(email(number), plan.first_name, plan.last_name, registration(number), picture=True, names=names)
        takeoff = (first_take_off + datetime.timedelta(seconds=plan.seconds_after_first)).astimezone(datetime.timezone.utc)
        tracker_start = takeoff - datetime.timedelta(minutes=TRACKER_START_MINUTES_BEFORE_TAKE_OFF)
        contestant = create_contestant_with_related_state(
            task,
            {
                "team": team,
                "contestant_number": number,
                "takeoff_time": takeoff,
                "tracker_start_time": tracker_start,
                "finished_by_time": takeoff + datetime.timedelta(minutes=FINISHED_BY_MINUTES_AFTER_TAKE_OFF),
                "minutes_to_starting_point": task.minutes_to_starting_point,
                "air_speed": plan.air_speed,
                "wind_speed": 0,
                "wind_direction": 0,
                "tracking_service": TrackingService.TRACCAR,
                "tracking_device": TRACKING_PILOT,
                "tracker_device_id": "",
                "schedule_locked": True,
            },
        )
        contestants.append((contestant, plan, team))
    return contestants


def demonstration_flight(contestant: Contestant, plan: Plan, seed: int):
    """The generated flight of a pilot of the demonstration route: the plan's errors on its gates."""
    return synthetic_flight_for(contestant, seed=seed + contestant.contestant_number, deviations=plan.deviations)


def fly_and_score(
    contestants: Sequence[tuple[Contestant, Plan, Team]],
    seed: int,
    fly: Callable[[Contestant, Plan, int], object] = demonstration_flight,
) -> tuple[list[SeededFlight], float]:
    """Each contestant's flight ([fly] makes it: the demonstration route's by default) scored by the real calculators in this
    process. Returns the flights and the seconds the scoring took."""
    started = time.monotonic()
    flights = []
    for contestant, plan, team in contestants:
        flight = fly(contestant, plan, seed)
        outcome = score_flight(contestant, flight.positions)
        track = ContestantTrack.objects.get(contestant=contestant)
        flights.append(
            SeededFlight(
                contestant_id=contestant.pk,
                number=contestant.contestant_number,
                name=str(team.crew.member1),
                registration=team.aeroplane.registration,
                air_speed=plan.air_speed,
                takeoff_time=contestant.takeoff_time,
                role=plan.role,
                deviations=[describe_deviation(deviation) for deviation in plan.deviations] + list(plan.extra),
                score=outcome["score"] if outcome["score"] is not None else track.score,
                positions=len(flight.positions),
            )
        )
    # Where the score is relative to the others (the best has the most, 1000, and the rest follow), the pilots scored before the
    # last one have a new score by now: what the database holds at the end is what the results show
    for flight in flights:
        track = ContestantTrack.objects.filter(contestant_id=flight.contestant_id).first()
        if track is not None and track.score is not None:
            flight.score = track.score
    return flights, time.monotonic() - started


def _demo_is_complete(contest: Contest) -> bool:
    tasks = list(contest.navigationtask_set.all())
    if len(tasks) != 1:
        return False
    contestants = list(tasks[0].contestant_set.all())
    return bool(contestants) and all(
        ContestantTrack.objects.filter(contestant=contestant, calculator_finished=True).exists()
        and contestant.contestantreceivedposition_set.exists()
        for contestant in contestants
    )


def _describe_existing(contest: Contest, result: SeedResult):
    task = contest.navigationtask_set.get()
    result.demo_contest, result.demo_task = contest, task
    for contestant in task.contestant_set.select_related("team__crew__member1", "team__aeroplane").order_by("contestant_number"):
        track = ContestantTrack.objects.filter(contestant=contestant).first()
        result.flights.append(
            SeededFlight(
                contestant_id=contestant.pk,
                number=contestant.contestant_number,
                name=str(contestant.team.crew.member1),
                registration=contestant.team.aeroplane.registration,
                air_speed=contestant.air_speed,
                takeoff_time=contestant.takeoff_time,
                role="",
                deviations=[],
                score=track.score if track else None,
                positions=contestant.contestantreceivedposition_set.count(),
            )
        )
    result.flight_day = (task.start_time).astimezone(ZoneInfo(TIME_ZONE)).date()


def seed(
    owner_email: str,
    *,
    reset: bool = False,
    flights: int = DEFAULT_FLIGHTS,
    seed: int = DEFAULT_SEED,
    day: Optional[datetime.date] = None,
    tutorial_name: str = TUTORIAL_CONTEST_NAME,
    demo_name: str = DEMO_CONTEST_NAME,
    spacing: Optional[tuple[int, int]] = None,
) -> SeedResult:
    """Makes (or, without a change, finds) the two contests for the user [owner_email]. See the module text."""
    started = time.monotonic()
    owner = MyUser.objects.filter(email__iexact=(owner_email or "").strip()).first()
    if owner is None:
        raise SeedError(f"There is no user with the e-mail address {owner_email!r}. The owner must be an existing user.")
    if not 1 <= flights <= MAXIMUM_FLIGHTS:
        raise SeedError(f"The number of flights must be between 1 and {MAXIMUM_FLIGHTS}.")
    day = day or datetime.datetime.now(ZoneInfo(TIME_ZONE)).date()
    result = SeedResult(owner=owner.email)
    # Before anything is changed: the names the contests will get (and an error when none is free)
    tutorial_name, demo_name = tutorial_name.strip(), demo_name.strip()
    if not tutorial_name or not demo_name or tutorial_name == demo_name:
        raise SeedError("The two contest names must be given and different.")
    # (Under --reset the owner's own contests are about to go and keep nothing: their names are free again.)
    for kind, base in ((KIND_TUTORIAL, tutorial_name), (KIND_DEMO, demo_name)):
        if not (reset and _own_contest(owner, kind)):
            _contest_name(owner, kind, base)
    with seeding_environment():
        if reset:
            result.removed = remove_seeded_data(owner)
        # The tutorial contest
        tutorial = _own_contest(owner, KIND_TUTORIAL)
        if tutorial is None:
            tutorial = _make_tutorial_contest(owner, day, tutorial_name)
            result.actions.append(f"made {tutorial.name!r}")
        else:
            result.actions.append(f"{tutorial.name!r} was already there")
        if tutorial.name != tutorial_name:
            result.notes.append(
                f"The name {tutorial_name!r} belongs to another contest (names are unique), so this one is called {tutorial.name!r}."
            )
        result.tutorial_contest = tutorial
        # The demonstration contest
        demo = _own_contest(owner, KIND_DEMO)
        if demo is not None and not _demo_is_complete(demo):
            result.removed.append(f"unfinished {demo.name!r} (id {demo.pk}) from an earlier run")
            _remove_contest(demo)
            _remove_persons(owner, "demo-pilot")
            demo = None
        if demo is None:
            _make_demo_contest(owner, day, flights, seed, result, demo_name, spacing)
            result.actions.append(f"made {result.demo_contest.name!r} with {len(result.flights)} scored flights")
        else:
            _describe_existing(demo, result)
            result.actions.append(
                f"{demo.name!r} was already there with {len(result.flights)} flights (use --reset to make it again)"
            )
        result.busy = busy_window(result.flights) if result.flights else None
    result.seconds = time.monotonic() - started
    return result
