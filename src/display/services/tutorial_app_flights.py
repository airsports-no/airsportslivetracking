"""Flights of the tutorial account itself, for filming the mobile app (the `tutorial_app_flights` command).

`tutorial_flights` and `tutorial_seed` make fictional pilots: the account that the tutorial tool logs in as is never one of
them, so the account has no flights and the app (which shows the signed-in person's own flights) is empty. This gives the
account's own Person, in a contest and task of its own (APP_CONTEST_NAME, "Starmoen Club Day": the same kind of task and route as the
demonstration contest's, so that the demonstration contest's field of ten pilots is never mixed with the account), one or more flights over (generated and scored by the real calculators in
this process, like those of `tutorial_flights`) and optionally one that is still to come, or is on right now, and the GPX
file of the flight to play into an emulator's GPS (`adb emu geo`), whose times are the flight's own.

How it recognises what it made (nothing is added to any model): the contest is the command's own by the marker
`tutorial_seed.MARKER_PREFIX + <owner id>/app` in its `contest_website`, as the other seeded contests are (so `seed_tutorial_data --reset`
removes it too, and --remove here empties it); the team's aeroplane has the registration
`LN-TA<owner id>-<task id>-<n>` (a digit never appears in a real Norwegian registration). Running it again for a task removes
those teams (with their contestants and results) and makes new ones; the Person and the crew (the account) are never removed or changed.
Earlier versions put the flights into the demonstration contest ("Starmoen Open"): every run removes the account's flights (recognised
by the same registrations) from the owner's demonstration contest and says so. Naming a task of the demonstration contest is refused.

The task gets `show_live_score_in_app` switched on, the setting the app's score and training mode (the gate countdown) need.
It concerns the apps only.
"""

import datetime
import random
from dataclasses import dataclass, field
from typing import Optional

from django.db.models import Q

from display.models import Contest, Contestant, ContestantTrack, Crew, Person, Team
from display.models import Aeroplane
from display.services.synthetic_flight_choices import positions_to_gpx, score_flight, synthetic_flight_for
from display.services.test_flights import _remove_results_of_team
from display.services.tutorial_flights import FlightsError, _gate_names, find_task
from display.services.tutorial_seed import (
    APP_CONTEST_NAME,
    DEMO_TASK_NAME,
    KIND_APP,
    KIND_CLUB,
    CLUB_NAME,
    KIND_DEMO,
    FINISHED_BY_MINUTES_AFTER_TAKE_OFF,
    ROLE_CLEAN,
    ROLE_TYPICAL,
    TRACKER_START_MINUTES_BEFORE_TAKE_OFF,
    _make_demo_task,
    _new_contest,
    _own_contest,
    describe_deviation,
    role_deviations,
    seeding_environment,
)
from display.utilities.tracking_definitions import TRACKING_PILOT, TrackingService
from django.db import transaction

REGISTRATION = "LN-TA{owner}-{task}-{number}"
OWN_REGISTRATION_PREFIX = "LN-TA{owner}-{task}-"
AIR_SPEED_KT = 80.0
# The flights over start this long before now (the first), and 40 minutes apart: over by now with a margin
FIRST_PAST_TAKE_OFF_HOURS_AGO = 3
PAST_SPACING_MINUTES = 40


@dataclass
class AppFlight:
    contestant_id: int
    number: int
    kind: str  # "past" or "ahead"
    takeoff_time: datetime.datetime
    tracker_start_time: datetime.datetime
    finished_by_time: datetime.datetime
    score: Optional[float] = None
    errors: list[str] = field(default_factory=list)
    gpx_path: Optional[str] = None


@dataclass
class AppFlightsResult:
    owner: str
    task_id: int
    task_name: str
    contest_id: int
    contest_name: str
    removed: int = 0
    removed_from_demonstration: int = 0
    flights: list[AppFlight] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "owner": self.owner,
            "contest": {"id": self.contest_id, "name": self.contest_name},
            "task": {"id": self.task_id, "name": self.task_name},
            "removed": self.removed,
            "removed_from_demonstration": self.removed_from_demonstration,
            "flights": [
                {
                    "contestant_id": flight.contestant_id,
                    "number": flight.number,
                    "kind": flight.kind,
                    "takeoff_time": flight.takeoff_time.isoformat(),
                    "tracker_start_time": flight.tracker_start_time.isoformat(),
                    "finished_by_time": flight.finished_by_time.isoformat(),
                    "score": flight.score,
                    "errors": flight.errors,
                    "gpx_path": flight.gpx_path,
                }
                for flight in self.flights
            ],
        }


def _own_teams(owner, task):
    prefix = OWN_REGISTRATION_PREFIX.format(owner=owner.pk, task=task.pk)
    return Team.objects.filter(aeroplane__registration__startswith=prefix)


def remove_account_flights(owner, task) -> int:
    """The teams this made for the task, with contestants, results and the aeroplanes (the person is left alone)."""
    removed = 0
    for team in list(_own_teams(owner, task)):
        for contest in Contest.objects.filter(Q(contestteam__team=team) | Q(contestsummary__team=team)).distinct():
            _remove_results_of_team(contest, team)
        aeroplane = team.aeroplane
        team.delete()  # the crew is the account's own and stays
        aeroplane.delete()
        removed += 1
    return removed


def remove_from_demonstration_contest(owner) -> int:
    """What earlier versions of this put into the owner's demonstration contest ("Starmoen Open"): the account's own teams there,
    recognised by the registration, and nothing else (the demonstration pilots are never touched)."""
    demonstration = _own_contest(owner, KIND_DEMO)
    if demonstration is None:
        return 0
    return sum(remove_account_flights(owner, task) for task in demonstration.navigationtask_set.all())


def remove_orphaned_account_teams(owner) -> int:
    """The owner's flight teams (registration LN-TA<owner id>-...) that no contestant of any task has any more, with their
    results and aeroplanes: what is left when the contest they were in has been deleted."""
    removed = 0
    for team in list(Team.objects.filter(aeroplane__registration__startswith=f"LN-TA{owner.pk}-")):
        if team.contestant_set.exists():
            continue
        for contest in Contest.objects.filter(Q(contestteam__team=team) | Q(contestsummary__team=team)).distinct():
            _remove_results_of_team(contest, team)
        aeroplane = team.aeroplane
        team.delete()
        aeroplane.delete()
        removed += 1
    return removed


def club_contest_and_task(owner, window_start: datetime.datetime, window_end: datetime.datetime):
    """The owner's own contest for the account's flights and its task (made when missing; the dates follow [window_start] to
    [window_end] every time, since the flights are made relative to now)."""
    from display.services.tutorial_seed import TIME_ZONE, _local_as_utc
    from zoneinfo import ZoneInfo

    contest = _own_contest(owner, KIND_APP)
    if contest is None:
        day = window_end.astimezone(ZoneInfo(TIME_ZONE)).date()
        contest = _new_contest(owner, KIND_APP, APP_CONTEST_NAME, day, 0, 23)
        _make_demo_task(owner, contest, window_start, window_end, route_name=f"{contest.name} route")
    task = contest.navigationtask_set.get(name=DEMO_TASK_NAME)
    local = window_end.astimezone(ZoneInfo(TIME_ZONE))
    contest.start_time = _local_as_utc(local.date(), 0).replace(tzinfo=ZoneInfo(TIME_ZONE))
    contest.finish_time = _local_as_utc(local.date(), 23).replace(tzinfo=ZoneInfo(TIME_ZONE))
    contest.save(update_fields=["start_time", "finish_time"])
    task.start_time, task.finish_time = window_start, window_end
    task.save(update_fields=["start_time", "finish_time"])
    return contest, task


def _new_team(person: Person, registration: str) -> Team:
    # One crew per person: the account's own, made with the profile or by an earlier run, is reused
    crew = Crew.objects.filter(member1=person, member2__isnull=True).first() or Crew.objects.create(member1=person)
    aeroplane = Aeroplane.objects.create(registration=registration)
    return Team.objects.create(crew=crew, aeroplane=aeroplane)


def _make_contestant(task, team: Person, number: int, takeoff: datetime.datetime) -> Contestant:
    from display.services.contestant_persistence import create_contestant_with_related_state

    return create_contestant_with_related_state(
        task,
        {
            "team": team,
            "contestant_number": number,
            "takeoff_time": takeoff,
            "tracker_start_time": takeoff - datetime.timedelta(minutes=TRACKER_START_MINUTES_BEFORE_TAKE_OFF),
            "finished_by_time": takeoff + datetime.timedelta(minutes=FINISHED_BY_MINUTES_AFTER_TAKE_OFF),
            "minutes_to_starting_point": task.minutes_to_starting_point,
            "air_speed": AIR_SPEED_KT,
            "wind_speed": 0,
            "wind_direction": 0,
            "tracking_service": TrackingService.TRACCAR,
            "tracking_device": TRACKING_PILOT,
            "tracker_device_id": "",
            "schedule_locked": True,
        },
    )


def add_account_flights(
    owner_email: str,
    task_name: Optional[str] = None,
    *,
    contest_name: Optional[str] = None,
    past: int = 1,
    ahead_minutes: Optional[float] = None,
    gpx_path: Optional[str] = None,
    seed: int = 7,
    remove_only: bool = False,
    now: Optional[datetime.datetime] = None,
) -> AppFlightsResult:
    """Replaces the account's flights in the task with [past] flights that are over and scored and, when [ahead_minutes] is
    given, one that takes off that many minutes from now (the tracker window opens ten minutes before: a number of ten or less
    is a flight that is on). [gpx_path]: where to write that flight's GPX file (it is not scored, so the live calculator can)."""
    from display.models import MyUser

    owner = MyUser.objects.filter(email__iexact=(owner_email or "").strip()).first()
    if owner is None:
        raise FlightsError(f"There is no user with the e-mail address {owner_email!r}.")
    person = Person.objects.filter(email__iexact=owner.email).first()
    if person is None:
        raise FlightsError(f"{owner.email} has no profile (Person): run tutorial_account first.")
    if past < 0 or past > 5:
        raise FlightsError("The number of flights that are over must be between 0 and 5.")
    if gpx_path and ahead_minutes is None:
        raise FlightsError("A GPX file is written for the flight that is ahead: give --ahead-minutes as well.")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    own_contest = task_name is None
    if not own_contest:
        task = find_task(owner, task_name, contest_name)
        demonstration = _own_contest(owner, KIND_DEMO)
        if demonstration is not None and task.contest_id == demonstration.pk:
            raise FlightsError(
                f"{task.contest.name!r} is the demonstration contest of seed_tutorial_data: the account's flights never go there. "
                "Leave out --task to use the account's own contest, or name another task."
            )
    with seeding_environment():
        with transaction.atomic():
            demonstration_removed = remove_from_demonstration_contest(owner)
            if own_contest and remove_only and _own_contest(owner, KIND_APP) is None:
                return AppFlightsResult(owner.email, 0, "", 0, "", removed_from_demonstration=demonstration_removed)
            if own_contest:
                # The window of the task: from before the first flight to after the last (all are relative to now)
                first = now - datetime.timedelta(hours=FIRST_PAST_TAKE_OFF_HOURS_AGO + 1)
                last = now + datetime.timedelta(minutes=max(ahead_minutes or 0, 0)) + datetime.timedelta(
                    minutes=PAST_SPACING_MINUTES * max(past, 1) + FINISHED_BY_MINUTES_AFTER_TAKE_OFF + 30
                )
                contest, task = club_contest_and_task(owner, first, last)
            result = AppFlightsResult(owner.email, task.pk, task.name, task.contest_id, task.contest.name)
            result.removed_from_demonstration = demonstration_removed
            result.removed = remove_account_flights(owner, task)
            if remove_only:
                return result
            if not task.show_live_score_in_app:
                task.show_live_score_in_app = True
                task.save(update_fields=["show_live_score_in_app"])
            number = max([n for n in task.contestant_set.values_list("contestant_number", flat=True)] or [0])
            rng = random.Random(seed)
            planned = []
            for index in range(past):
                takeoff = (now - datetime.timedelta(hours=FIRST_PAST_TAKE_OFF_HOURS_AGO)).replace(second=0, microsecond=0)
                takeoff += datetime.timedelta(minutes=PAST_SPACING_MINUTES * index)
                planned.append(("past", takeoff))
            if ahead_minutes is not None:
                takeoff = (now + datetime.timedelta(minutes=ahead_minutes)).replace(second=0, microsecond=0)
                planned.append(("ahead", takeoff))
            contestants = []
            for kind, takeoff in planned:
                number += 1
                team = _new_team(person, REGISTRATION.format(owner=owner.pk, task=task.pk, number=number))
                contestants.append((kind, _make_contestant(task, team, number, takeoff)))
        for kind, contestant in contestants:
            flight = AppFlight(
                contestant.pk,
                contestant.contestant_number,
                kind,
                contestant.takeoff_time,
                contestant.tracker_start_time,
                contestant.finished_by_time,
            )
            gates = _gate_names(contestant)
            deviations = role_deviations(rng, ROLE_TYPICAL if kind == "past" else ROLE_CLEAN, 0, timed=gates or ())
            flight.errors = [describe_deviation(deviation) for deviation in deviations]
            synthetic = synthetic_flight_for(contestant, seed=seed + contestant.contestant_number, deviations=deviations)
            if kind == "past":
                outcome = score_flight(contestant, synthetic.positions)
                track = ContestantTrack.objects.get(contestant=contestant)
                flight.score = outcome["score"] if outcome["score"] is not None else track.score
            elif gpx_path:
                with open(gpx_path, "w", encoding="utf-8") as output:
                    output.write(positions_to_gpx(synthetic.positions))
                flight.gpx_path = gpx_path
            result.flights.append(flight)
    return result


# ---------------------------------------------------------------------------------------------------------------------
# A local club flight that is open for registration today (the app's "Register today" list)
# ---------------------------------------------------------------------------------------------------------------------

CLUB_AEROPLANE = "LN-TA{owner}-C1"  # the account's aeroplane in the club contest: LN-TA<owner id>- is what the reset recognises
CLUB_AIR_SPEED_KT = 90.0
# Fictional club pilots with a start time ahead, so the task looks alive: minutes from now (the account books between them)
CLUB_PILOTS = ((11, 30), (12, 90), (13, 150))
CLUB_PILOT_NUMBER_BASE = 90  # demo-pilot-<owner id>-9n@demo.invalid, LN-DM<owner id>-9n: never one of the demonstration contest's
LAST_CLUB_HOUR = 21  # the window is open until this hour local time, or five hours from now when that is later


TASK_PRECISION = "precision"
TASK_CONTRACT = "contract_navigation"
TASK_TYPES = (TASK_PRECISION, TASK_CONTRACT)

# The route of the club's contract navigation task (2.A3): SP, MP and FP and five free catalogue turn points around them, the ones of
# the 2.A3 tutorial, near the demonstration contest's area
CONTRACT_SP = (60.795, 11.14)
CONTRACT_MP = (60.835, 11.285)
CONTRACT_FP = (60.795, 11.43)
CONTRACT_CATALOGUE = ((60.87, 11.19), (60.765, 11.215), (60.872, 11.36), (60.765, 11.355), (60.805, 11.285))


@dataclass
class ClubFlightResult:
    owner: str
    contest_id: int = 0
    contest_name: str = ""
    task_id: int = 0
    task_name: str = ""
    task_type: str = TASK_PRECISION
    window_start: Optional[datetime.datetime] = None
    window_end: Optional[datetime.datetime] = None
    pilots: list[str] = field(default_factory=list)
    removed_flights: int = 0
    removed: bool = False

    def as_dict(self) -> dict:
        return {
            "owner": self.owner,
            "contest": {"id": self.contest_id, "name": self.contest_name},
            "task": {"id": self.task_id, "name": self.task_name, "type": self.task_type},
            "window_start": self.window_start.isoformat() if self.window_start else None,
            "window_end": self.window_end.isoformat() if self.window_end else None,
            "pilots": self.pilots,
            "removed_flights": self.removed_flights,
            "removed": self.removed,
        }


def club_task_name(local: datetime.datetime, task_type: str = TASK_PRECISION) -> str:
    """A club event named by the day it is for: "Sunday morning navigation" ("Sunday morning contract navigation")."""
    part = "morning" if local.hour < 12 else "afternoon" if local.hour < 17 else "evening"
    kind = "contract navigation" if task_type == TASK_CONTRACT else "navigation"
    return f"{local:%A} {part} {kind}"


def _task_is_of_type(task, task_type: str) -> bool:
    from display.utilities.task_types import CONTRACT_NAVIGATION_TIME_CONTROLS

    return (task.task_subtype == CONTRACT_NAVIGATION_TIME_CONTROLS) == (task_type == TASK_CONTRACT)


def _remove_club_task(task) -> None:
    """A club task with its route, editable route and scorecard copy (the contest and its other content stay)."""
    from display.services.tutorial_seed import _delete_object_permissions

    route, editable_route = task.route, task.editable_route
    scorecard = task.scorecard if task.scorecard is not None and task.scorecard.pk != task.original_scorecard_id else None
    items = [(type(item), item.pk) for item in (route, scorecard, editable_route) if item is not None]
    task.delete()  # the website's own deletion signals may take the route with it
    for model, pk in items:
        for item in model.objects.filter(pk=pk):
            _delete_object_permissions(item)
            item.delete()


def _make_contract_task(owner, contest, window_start, window_end, task_name: str):
    """A contract navigation task (2.A3) as the website's task creation makes it: the route SP, MP, FP with free catalogue points, the
    CIMA scorecard, self management on."""
    from guardian.shortcuts import assign_perm

    from display.models import EditableRoute, NavigationTask, Scorecard
    from display.services.route_geojson import contract_route_from_points
    from display.services.tutorial_seed import TRACKER_START_MINUTES_BEFORE_TAKE_OFF
    from display.services.capacity_enforcement import assert_can_add_navigation_task
    from display.utilities.task_types import CIMA_PRECISION_SCORECARD, CONTRACT_NAVIGATION_TIME_CONTROLS

    scorecard = Scorecard.get_originals().filter(shortcut_name=CIMA_PRECISION_SCORECARD).first()
    if scorecard is None:
        from display.default_scorecards.create_scorecards import create_scorecards

        create_scorecards()
        scorecard = Scorecard.get_originals().get(shortcut_name=CIMA_PRECISION_SCORECARD)
    with transaction.atomic():
        editable_route = EditableRoute.objects.create(
            name=f"{contest.name} contract route",
            route=contract_route_from_points(CONTRACT_SP, CONTRACT_MP, CONTRACT_FP, CONTRACT_CATALOGUE),
        )
        for permission in ("change_editableroute", "delete_editableroute", "view_editableroute"):
            assign_perm(f"display.{permission}", owner, editable_route)
        assert_can_add_navigation_task(contest, task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS, user=owner)
        route = editable_route.create_route(
            scorecard.calculator, scorecard, None, None, task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS
        )
        for permission in ("view_route", "delete_route", "change_route"):
            assign_perm(f"display.{permission}", owner, route)
        return NavigationTask.create(
            name=task_name,
            allow_self_management=True,
            contest=contest,
            route=route,
            editable_route=editable_route,
            original_scorecard=scorecard,
            task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS,
            start_time=window_start - datetime.timedelta(minutes=TRACKER_START_MINUTES_BEFORE_TAKE_OFF),
            finish_time=window_end,
            is_public=False,
        )


def remove_unused_club() -> bool:
    """The club of the club contest, when no team refers to it any more (the reset has just removed the teams)."""
    from display.models import Club
    from display.models.access_control import ClubManagerMembership

    club = Club.objects.filter(name=CLUB_NAME).first()
    if club is None or Team.objects.filter(club=club).exists() or ClubManagerMembership.objects.filter(club=club).exists():
        return False
    club.delete()
    return True


def _remove_club_pilots(owner) -> int:
    """The fictional club pilots (demo-pilot-<owner id>-91 and up) with their teams; returns how many could not be removed."""
    from display.services.tutorial_seed import PILOT_EMAIL, remove_person

    emails = [PILOT_EMAIL.format(owner=owner.pk, number=CLUB_PILOT_NUMBER_BASE + index + 1) for index in range(len(CLUB_PILOTS))]
    return sum(1 for person in Person.objects.filter(email__in=emails) if not remove_person(person))


def _remove_club_flights(contest) -> int:
    """Every flight in the club contest's tasks (the account's and the fictional pilots'), with their results."""
    removed = 0
    for task in contest.navigationtask_set.all():
        for contestant in list(task.contestant_set.all()):
            contestant.delete()
            removed += 1
    return removed


CLUB_CONTEST_PERMISSIONS = ("delete_contest", "view_contest", "add_contest", "change_contest")


def _set_club_viewpoint(contest, task, owner, as_pilot: bool) -> None:
    """Who the account is in the club contest. Default: its organiser (the contest is private, the account has every right in it, as
    after the website's contest form). [as_pilot]: an ordinary pilot of a club someone else runs: the contest and its task are public
    (the way a pilot finds them) and the account has no right of an organiser in the contest, so that its pages show what a pilot sees
    (no settings, set-up list or permissions). Run every time, so that a flag left out puts the contest back."""
    from guardian.shortcuts import assign_perm, remove_perm

    for permission in CLUB_CONTEST_PERMISSIONS:
        (remove_perm if as_pilot else assign_perm)(permission, owner, contest)
    if as_pilot:
        task.make_public()  # also makes the contest public
    elif contest.is_public or task.is_public:
        contest.make_private()  # also makes its tasks private


def open_club_flight(
    owner_email: str,
    *,
    remove_only: bool = False,
    now: Optional[datetime.datetime] = None,
    as_pilot: bool = False,
    task_type: str = TASK_PRECISION,
) -> ClubFlightResult:
    """
    A small local club ("Starmoen Flying Club") with a flight that is open for registration today, for the app's "Register today"
    list: a task named for the day ("Sunday morning navigation": precision, on the demonstration route) that allows self
    management, with a window from before now to tonight, and the contest's location set. The account owns the contest, which
    is enough to register in it (NavigationTaskParticipantPermissions lets whoever may change the contest take part), and
    already has its team there: its crew, an aeroplane and the club, so the booking form is filled and asks only for a time. A
    few fictional club pilots have flights ahead. Nothing is registered for the account: it books the flight itself, in the
    app. Running it again makes the window follow the clock and removes every flight in the contest first; with [remove_only]
    the contest and its pilots are removed (as seed_tutorial_data --reset does).

    [task_type] TASK_CONTRACT makes the club's task a contract navigation task (2.A3: the pilot declares the free turn points to fly and the
    period T after booking) instead of the precision task; the task of the other kind is replaced, so a run always leaves the kind asked for.
    """
    from display.models import Club, ContestTeam, MyUser
    from display.services.tutorial_seed import (
        CLUB_CONTEST_NAME,
        PILOT_EMAIL,
        PILOT_NAMES,
        TIME_ZONE,
        _local_as_utc,
        _remove_contest,
        new_pilot_team,
    )
    from zoneinfo import ZoneInfo

    if task_type not in TASK_TYPES:
        raise FlightsError(f"The task type must be one of {', '.join(TASK_TYPES)}.")
    owner = MyUser.objects.filter(email__iexact=(owner_email or "").strip()).first()
    if owner is None:
        raise FlightsError(f"There is no user with the e-mail address {owner_email!r}.")
    person = Person.objects.filter(email__iexact=owner.email).first()
    if person is None:
        raise FlightsError(f"{owner.email} has no profile (Person): run tutorial_account first.")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    result = ClubFlightResult(owner.email)
    with seeding_environment():
        with transaction.atomic():
            contest = _own_contest(owner, KIND_CLUB)
            if remove_only:
                if contest is not None:
                    _remove_contest(contest)
                    result.removed = True
                _remove_club_pilots(owner)
                remove_orphaned_account_teams(owner)
                remove_unused_club()
                return result
            local = now.astimezone(ZoneInfo(TIME_ZONE))
            window_start = datetime.datetime.combine(local.date(), datetime.time(0), tzinfo=ZoneInfo(TIME_ZONE)).astimezone(
                datetime.timezone.utc
            )  # from local midnight: open now whatever the hour
            window_end = max(
                datetime.datetime.combine(local.date(), datetime.time(LAST_CLUB_HOUR), tzinfo=ZoneInfo(TIME_ZONE)),
                now + datetime.timedelta(hours=5),
            ).astimezone(datetime.timezone.utc)
            task_name = club_task_name(local, task_type)
            if contest is None:
                contest = _new_contest(owner, KIND_CLUB, CLUB_CONTEST_NAME, local.date(), 8, LAST_CLUB_HOUR)
            result.removed_flights = _remove_club_flights(contest)
            task = contest.navigationtask_set.first()
            if task is not None and not _task_is_of_type(task, task_type):
                _remove_club_task(task)
                task = None
            if task is None:
                if task_type == TASK_CONTRACT:
                    task = _make_contract_task(owner, contest, window_start, window_end, task_name)
                else:
                    task = _make_demo_task(
                        owner,
                        contest,
                        window_start,
                        window_end,
                        route_name=f"{contest.name} route",
                        task_name=task_name,
                        allow_self_management=True,
                    )
            contest.start_time = _local_as_utc(local.date(), 8).replace(tzinfo=ZoneInfo(TIME_ZONE))
            contest.finish_time = _local_as_utc(local.date(), LAST_CLUB_HOUR).replace(tzinfo=ZoneInfo(TIME_ZONE))
            contest.save(update_fields=["start_time", "finish_time"])
            task.name = task_name
            task.start_time, task.finish_time = window_start, window_end
            task.allow_self_management = True
            task.save(update_fields=["name", "start_time", "finish_time", "allow_self_management"])
            _set_club_viewpoint(contest, task, owner, as_pilot)

            # The account's team in the club contest: its crew, an aeroplane and the club (the booking form needs both)
            club, _ = Club.objects.get_or_create(name=CLUB_NAME, defaults={"country": "NO"})
            crew = Crew.objects.filter(member1=person, member2__isnull=True).first() or Crew.objects.create(member1=person)
            registration = CLUB_AEROPLANE.format(owner=owner.pk)
            aeroplane, _ = Aeroplane.objects.get_or_create(registration=registration)
            team = Team.objects.filter(aeroplane=aeroplane).first() or Team.objects.create(crew=crew, aeroplane=aeroplane, club=club)
            if team.club_id != club.pk or team.crew_id != crew.pk:
                team.club, team.crew = club, crew
                team.save(update_fields=["club", "crew"])
            ContestTeam.objects.update_or_create(
                contest=contest,
                team=team,
                defaults={"air_speed": CLUB_AIR_SPEED_KT, "tracking_device": TRACKING_PILOT, "tracker_device_id": ""},
            )

            # The fictional club pilots, with start times ahead
            _remove_club_pilots(owner)
            number = 0
            for index, (name_index, minutes) in enumerate(CLUB_PILOTS):
                first, last = PILOT_NAMES[name_index]
                email = PILOT_EMAIL.format(owner=owner.pk, number=CLUB_PILOT_NUMBER_BASE + index + 1)
                club_team = new_pilot_team(email, first, last, f"LN-DM{owner.pk}-{CLUB_PILOT_NUMBER_BASE + index + 1}")
                club_team.club = club
                club_team.save(update_fields=["club"])
                ContestTeam.objects.create(contest=contest, team=club_team, air_speed=80.0 + 5 * index, tracking_device=TRACKING_PILOT)
                takeoff = (now + datetime.timedelta(minutes=minutes)).replace(second=0, microsecond=0)
                takeoff -= datetime.timedelta(minutes=takeoff.minute % 5)
                number += 1
                _make_contestant(task, club_team, number, takeoff)
                result.pilots.append(f"{first} {last} {takeoff:%H:%M}Z")
    result.contest_id, result.contest_name = contest.pk, contest.name
    result.task_id, result.task_name = task.pk, task.name
    result.task_type = task_type
    result.window_start, result.window_end = window_start, window_end
    return result
