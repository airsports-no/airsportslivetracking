"""Flights of the tutorial account itself, for filming the mobile app (the `tutorial_app_flights` command).

`tutorial_flights` and `tutorial_seed` make fictional pilots: the account that the tutorial tool logs in as is never one of
them, so the account has no flights and the app (which shows the signed-in person's own flights) is empty. This gives the
account's own Person, in a task that already exists, one or more flights over (generated and scored by the real calculators in
this process, like those of `tutorial_flights`) and optionally one that is still to come, or is on right now, and the GPX
file of the flight to play into an emulator's GPS (`adb emu geo`), whose times are the flight's own.

How it recognises what it made (nothing is added to any model): the team's aeroplane has the registration
`LN-TA<owner id>-<task id>-<n>` (a digit never appears in a real Norwegian registration). Running it again for a task removes
those teams (with their contestants and results) and makes new ones; the Person and the crew (the account) are never removed or changed.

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
    FINISHED_BY_MINUTES_AFTER_TAKE_OFF,
    ROLE_CLEAN,
    ROLE_TYPICAL,
    TRACKER_START_MINUTES_BEFORE_TAKE_OFF,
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
    flights: list[AppFlight] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "owner": self.owner,
            "contest": {"id": self.contest_id, "name": self.contest_name},
            "task": {"id": self.task_id, "name": self.task_name},
            "removed": self.removed,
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
    task_name: str,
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
    task = find_task(owner, task_name, contest_name)
    result = AppFlightsResult(owner.email, task.pk, task.name, task.contest_id, task.contest.name)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    with seeding_environment():
        with transaction.atomic():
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
