import datetime
import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from display.utilities.calculate_gate_times import calculate_and_get_relative_gate_times
from display.contestant_scheduling.contestant_scheduler import TeamDefinition, Solver
from display.models import NavigationTask, ContestTeam, Contestant
from display.services import tracking_window
from display.services.contestant_task_compiler import ContestantTaskCompiler
from display.utilities.tracking_definitions import (
    TRACKING_COPILOT,
    TRACKING_DEVICE,
    TRACKING_PILOT,
    TRACKING_PILOT_AND_COPILOT,
)
from display.utilities.task_types import LANDING

logger = logging.getLogger(__name__)


def _build_default_declaration_payload(navigation_task: NavigationTask) -> dict:
    """
    Scheduler-created contestants requiring a contract-navigation declaration start genuinely
    undeclared. This previously synthesized a placeholder using only the first two available
    catalogue turnpoints - which silently looked like a real, valid declaration (hiding the
    missing-declaration warning) even though no pilot or organizer had ever reviewed it, and per
    the CIMA 2.A3 rules a pilot's choice of which catalogue turnpoints to declare isn't something
    a sensible default can stand in for anyway. Kept as its own function (rather than inlining {}
    at each call site) so the callers below stay declarative about what they're seeding, and so
    existing tests can still mock it independent of schedule_and_create_contestants' other
    behavior.
    """
    return {}


@dataclass
class ScheduleResult:
    """
    The outcome of a scheduling run.

    messages: why the run was refused (empty on success).
    notes: neutral remarks about a schedule that was made.
    warnings: things the organiser should look at, about a schedule that was made (clashes with other tasks, flights
    that end after the task's finish time).
    """

    success: bool
    messages: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    # What the run does (or would do, for a dry run): see SchedulePlan. None for a landing task.
    plan: Optional["SchedulePlan"] = None


def _remember_schedule_start(navigation_task: NavigationTask, first_takeoff_time: datetime.datetime) -> None:
    # The next default of "Reschedule From". Only a run that worked may change it.
    navigation_task.schedule_start_time = first_takeoff_time
    navigation_task.save(update_fields=["schedule_start_time"])


def schedule_and_create_contestants(
    navigation_task: NavigationTask,
    contest_teams_pks: List[int],
    first_takeoff_time: datetime.datetime,
    tracker_leadtime_minutes: int,
    aircraft_switch_time_minutes: int,
    tracker_switch_time: int,
    minimum_start_interval: int,
    minimum_finish_interval: int,
    crew_switch_time: int,
    next_takeoff_time: datetime.datetime = None,
    include_self_booked: bool = False,
    confirmed_fingerprint: Optional[str] = None,
) -> Tuple[bool, List[str]]:
    """
    Run the scheduler; returns (success, every message: refusal reasons, notes and warnings). A run that would delete
    flights needs confirmed_fingerprint (see run_schedule).
    """
    result = run_schedule(
        navigation_task,
        contest_teams_pks,
        first_takeoff_time,
        tracker_leadtime_minutes,
        aircraft_switch_time_minutes,
        tracker_switch_time,
        minimum_start_interval,
        minimum_finish_interval,
        crew_switch_time,
        next_takeoff_time,
        include_self_booked=include_self_booked,
        confirmed_fingerprint=confirmed_fingerprint,
    )
    return result.success, result.messages + result.notes + result.warnings


def run_schedule(
    navigation_task: NavigationTask,
    contest_teams_pks: List[int],
    first_takeoff_time: datetime.datetime,
    tracker_leadtime_minutes: int,
    aircraft_switch_time_minutes: int,
    tracker_switch_time: int,
    minimum_start_interval: int,
    minimum_finish_interval: int,
    crew_switch_time: int,
    next_takeoff_time: datetime.datetime = None,
    include_self_booked: bool = False,
    dry_run: bool = False,
    confirmed_fingerprint: Optional[str] = None,
) -> ScheduleResult:
    """
    Make the schedule, or with dry_run work it out and return what it would do (result.plan) without writing anything.
    Raises SchedulePlanChanged when the run would delete flights and confirmed_fingerprint is missing or is not the
    fingerprint of the plan the run makes.
    """
    if next_takeoff_time is None:
        next_takeoff_time = first_takeoff_time
    if LANDING in navigation_task.scorecard.task_type:
        # The intervals, the switch times and the lead time do not apply: see schedule_landing_task.
        return schedule_landing_task(
            navigation_task,
            contest_teams_pks,
            first_takeoff_time,
            next_takeoff_time,
            include_self_booked=include_self_booked,
            dry_run=dry_run,
            confirmed_fingerprint=confirmed_fingerprint,
        )
    return schedule_and_create_contestants_navigation_tasks(
        navigation_task,
        contest_teams_pks,
        first_takeoff_time,
        tracker_leadtime_minutes,
        aircraft_switch_time_minutes,
        tracker_switch_time,
        minimum_start_interval,
        minimum_finish_interval,
        crew_switch_time,
        next_takeoff_time,
        include_self_booked=include_self_booked,
        dry_run=dry_run,
        confirmed_fingerprint=confirmed_fingerprint,
    )


LANDING_NOTE = (
    "This is a landing task: every flight gets the same take-off time and is tracked for the whole task window; the flights are "
    "not put in order. The start and finish intervals, the switch times and the tracker lead time do not apply."
)


def schedule_landing_task(
    navigation_task: NavigationTask,
    contest_teams_pks: List[int],
    first_takeoff_time: datetime.datetime,
    next_takeoff_time: datetime.datetime,
    include_self_booked: bool = False,
    dry_run: bool = False,
    confirmed_fingerprint: Optional[str] = None,
) -> ScheduleResult:
    """
    A landing task has no route to fly and no order: the pilots land when they like inside the task's window. A run gives
    every ticked team a flight that takes off at [next_takeoff_time] and is tracked from the task's start to its finish; nothing
    is solved and the intervals of the form are not used.

    Per flight, as in the other tasks: a flight that has flown, is locked, or was booked by the pilot (unless
    include_self_booked) is left as it is; the other flights of a ticked team get the new time (a team with two flights has
    both re-timed; nothing is deleted); a ticked team with no flight gets one; the flights of an unticked team are not touched.
    Flights that ended before Reschedule From are left alone. A dry run returns the plan and writes nothing; a real run is
    made inside one transaction.
    """
    window_start, window_end = navigation_task.start_time, navigation_task.finish_time
    if not (window_start <= next_takeoff_time <= window_end):
        zone = navigation_task.contest.time_zone
        return ScheduleResult(
            False,
            [
                f"The take-off time {_format_local(navigation_task, next_takeoff_time)} ({zone}) is outside the task's window, "
                f"{_format_local(navigation_task, window_start)} to {_format_local(navigation_task, window_end)}. "
                "In a landing task every flight takes off inside the window."
            ],
        )
    # contest= scoping is deliberate: contest_teams_pks is client-supplied (only coerced to ints by
    # _normalize_contest_team_ids, no ownership check), so without this an organiser could pull another contest's team - and
    # its tracker_device_id - into this task.
    selected_contest_teams = list(
        ContestTeam.objects.filter(pk__in=contest_teams_pks, contest=navigation_task.contest)
        .select_related("team__crew__member1", "team__crew__member2", "team__aeroplane")
        .order_by("pk")
    )
    selected_team_ids = {ct.team_id for ct in selected_contest_teams}

    movable_by_team, fixed = {}, []
    team_done = set()  # ticked teams that already have a flight the run must not touch
    for contestant in scheduling_flights(navigation_task):
        if contestant.finished_by_time < first_takeoff_time:
            continue
        if contestant.schedule_locked or has_flown(contestant) or (
            contestant.self_registered and not include_self_booked
        ):
            fixed.append(contestant)
            if contestant.schedule_locked or has_flown(contestant):
                team_done.add(contestant.team_id)
        elif contestant.team_id in selected_team_ids:
            movable_by_team.setdefault(contestant.team_id, []).append(contestant)

    takeoff = _whole_second_utc(next_takeoff_time)
    retimed, created = [], []
    for contest_team in selected_contest_teams:
        if contest_team.team_id in team_done:
            continue
        own = movable_by_team.get(contest_team.team_id, [])
        if own:
            retimed.extend((_Flight(contest_team, c, None), takeoff) for c in own)  # type: ignore[arg-type]
        elif not any(c.team_id == contest_team.team_id for c in fixed):
            created.append((_Flight(contest_team, None, None), takeoff))  # type: ignore[arg-type]
    plan = _make_plan([], retimed, created, fixed, include_self_booked)
    notes = [LANDING_NOTE]
    if dry_run:
        return ScheduleResult(True, [], notes, [], plan=plan)
    # Re-timing existing flights needs the confirmation of what was shown
    _check_confirmation(plan, confirmed_fingerprint, require=True)

    with transaction.atomic():
        started = _started_since_the_check(navigation_task, [f.existing for f, _ in retimed])
        # Numbers by list position (index + 1) collided with any contestant already in the task for a team NOT in the
        # current selection (e.g. a mixed re-run: some teams already scheduled, some new) - raising IntegrityError on the
        # (navigation_task, contestant_number) unique constraint. Track every number already in use across the whole task
        # instead, and hand out the next free one to each newly-created contestant.
        used_numbers = set(navigation_task.contestant_set.values_list("contestant_number", flat=True))
        next_number = 1
        touched = []
        for flight, _takeoff in retimed:
            if flight.existing.pk in started:
                continue
            contestant = flight.existing
            contestant.takeoff_time = takeoff
            contestant.finished_by_time = window_end
            contestant.tracker_start_time = window_start
            contestant.save()
            ContestantTaskCompiler(contestant).compile_keeping_declaration(
                _build_default_declaration_payload(navigation_task)
            )
            touched.append(contestant.pk)
        for flight, _takeoff in created:
            contest_team = flight.contest_team
            while next_number in used_numbers:
                next_number += 1
            used_numbers.add(next_number)
            contestant = Contestant.objects.create(
                takeoff_time=takeoff,
                finished_by_time=window_end,
                air_speed=contest_team.air_speed,
                wind_speed=navigation_task.wind_speed,
                wind_direction=navigation_task.wind_direction,
                team=contest_team.team,
                minutes_to_starting_point=navigation_task.minutes_to_starting_point,
                navigation_task=navigation_task,
                tracking_service=contest_team.tracking_service,
                tracker_device_id=contest_team.tracker_device_id,
                tracking_device=contest_team.tracking_device,
                tracker_start_time=window_start,
                contestant_number=next_number,
            )
            ContestantTaskCompiler(contestant).compile(
                declaration_payload=_build_default_declaration_payload(navigation_task),
                force=True,
            )
            touched.append(contestant.pk)
        _remember_schedule_start(navigation_task, first_takeoff_time)
    warnings = _started_warning([f.existing for f, _ in retimed if f.existing.pk in started])
    warnings.extend(_overlap_warnings(navigation_task, list(navigation_task.contestant_set.filter(pk__in=touched))))
    return ScheduleResult(True, [], notes, warnings, plan=plan)


DELETE_TEAM_UNTICKED = "team_unticked"
DELETE_EXTRA_FLIGHT = "extra_flight"
DELETE_REASON_TEXT = {
    DELETE_TEAM_UNTICKED: "the team is not ticked",
    DELETE_EXTRA_FLIGHT: "an extra flight of a ticked team (a ticked team keeps one flight in a run); to keep it, cancel and lock it on the timeline (double-click)",
}


SOLUTION_MEMORY_SECONDS = 600


def _solution_key(definitions: List[TeamDefinition], settings: list) -> str:
    """Everything the solver is given, as one key: two runs with the same key would get the same problem."""
    rows = [
        [
            d.pk,
            d.flight_time,
            d.tracker_id,
            d.tracker_service,
            d.aircraft_registration,
            d.member1,
            d.member2,
            d.frozen,
            d.start_time.isoformat() if d.start_time else None,
            d.hint_start_time.isoformat() if d.hint_start_time else None,
            d.air_speed,
            d.resource_only,
            [m.isoformat() for m in d.tracker_window] if d.tracker_window else None,
        ]
        for d in sorted(definitions, key=lambda d: d.pk)
    ]
    return "schedule_solution:" + hashlib.sha256(json.dumps([rows, settings], default=str).encode()).hexdigest()


def _cached_solution(key: str) -> Optional[dict]:
    try:
        return cache.get(key)
    except Exception:
        logger.warning("Could not read a stored schedule", exc_info=True)
        return None


def _remember_solution(key: str, value: dict) -> None:
    try:
        cache.set(key, value, SOLUTION_MEMORY_SECONDS)
    except Exception:
        logger.warning("Could not store the schedule of a check", exc_info=True)


class SchedulePlanChanged(Exception):
    """
    The run would do something other than what the organiser was shown and confirmed (or deletes without a confirmation).
    plan is what the run would do now, so that it can be shown to be confirmed instead.
    """

    def __init__(self, message: str, plan: Optional["SchedulePlan"] = None):
        super().__init__(message)
        self.plan = plan


@dataclass
class SchedulePlan:
    """
    What a run does, as shown to the organiser before it is made. The fingerprint covers what must not change
    unseen between the preview and the run: the flights that would be deleted, the flights that are re-timed (which of
    them, not to what: the solver's choice of times is not part of what was confirmed) and the teams that get a flight.
    """

    deletions: List[dict] = field(default_factory=list)
    retimed: List[dict] = field(default_factory=list)
    created: List[dict] = field(default_factory=list)
    kept_self_booked: List[dict] = field(default_factory=list)
    kept_flown: List[dict] = field(default_factory=list)
    fingerprint: str = ""

    @property
    def needs_confirmation(self) -> bool:
        """A run that only creates flights (or changes nothing) needs no confirmation; one that deletes or moves does."""
        return bool(self.deletions or self.retimed)

    def as_dict(self) -> dict:
        return {
            "deletions": self.deletions,
            "retimed": self.retimed,
            "created": self.created,
            "kept_self_booked": self.kept_self_booked,
            "kept_flown": self.kept_flown,
            "fingerprint": self.fingerprint,
            "needs_confirmation": self.needs_confirmation,
        }


def _whole_second_utc(moment: datetime.datetime) -> datetime.datetime:
    return moment.replace(microsecond=0).astimezone(datetime.timezone.utc)


def _flight_minutes(
    navigation_task: NavigationTask,
    air_speed: float,
    wind_speed: float,
    wind_direction: float,
    minutes_to_starting_point: float,
    cache: dict,
) -> float:
    """From take-off to landing, as the scheduler plans a flight: starting point, the route, and the landing allowance."""
    key = (air_speed, wind_speed, wind_direction, minutes_to_starting_point)
    if key not in cache:
        gate_times = calculate_and_get_relative_gate_times(navigation_task.route, air_speed, wind_speed, wind_direction)
        if gate_times:
            flight_duration = gate_times[-1][1]
        else:
            # No route backbone (2.A6 Turnpoint hunt/2.B2 Limited fuel turnpoint hunt explicitly
            # forbid one - see TaskTypeDefinition.has_backbone - so route.waypoints is empty and
            # there's no route_waypoint chain to compute a flight duration from). Fall back to
            # the scorecard's configured maximum task duration instead: the contestant is
            # allotted this much time to hunt turnpoints, not a fixed route to fly.
            maximum_task_duration_minutes = navigation_task.scorecard.maximum_task_duration_minutes
            if maximum_task_duration_minutes is None:
                raise ValidationError(
                    "This task has no route backbone to compute a flight duration from. Set "
                    "'Maximum task duration' on the scorecard before scheduling contestants."
                )
            flight_duration = datetime.timedelta(minutes=maximum_task_duration_minutes)
        duration = (
            datetime.timedelta(minutes=minutes_to_starting_point + navigation_task.minutes_to_landing) + flight_duration
        )
        cache[key] = duration.total_seconds() / 60
    return cache[key]


def has_flown(contestant: Contestant) -> bool:
    """
    A flight that a run must never delete or re-time: the calculator has started (the rule of Contestant.clean, which
    refuses to change the timing then), or it has a track, a score or a gate passing. Reads the annotations of
    scheduling_flights when they are there.
    """
    track = getattr(contestant, "contestanttrack", None)
    if track is not None and (
        track.calculator_started or track.calculator_finished or track.passed_starting_gate or track.passed_finish_gate
    ):
        return True
    if hasattr(contestant, "has_score_log"):
        return bool(contestant.has_score_log or contestant.has_received_positions or contestant.has_uploaded_track)
    from display.models import ContestantReceivedPosition, ContestantUploadedTrack, ScoreLogEntry

    return (
        ScoreLogEntry.objects.filter(contestant=contestant).exists()
        or ContestantReceivedPosition.objects.filter(contestant=contestant).exists()
        or ContestantUploadedTrack.objects.filter(contestant=contestant).exists()
    )


def _with_flown_annotations(queryset):
    from display.models import ContestantReceivedPosition, ContestantUploadedTrack, ScoreLogEntry

    return queryset.annotate(
        has_score_log=Exists(ScoreLogEntry.objects.filter(contestant=OuterRef("pk"))),
        has_received_positions=Exists(ContestantReceivedPosition.objects.filter(contestant=OuterRef("pk"))),
        has_uploaded_track=Exists(ContestantUploadedTrack.objects.filter(contestant=OuterRef("pk"))),
    )


def scheduling_flights(navigation_task: NavigationTask) -> List[Contestant]:
    """Every flight of the task, with what the run needs to know about each."""
    return list(
        _with_flown_annotations(
            navigation_task.contestant_set.select_related(
                "contestanttrack", "team__crew__member1", "team__crew__member2", "team__aeroplane"
            )
        ).order_by("takeoff_time", "pk")
    )


def _started_since_the_check(navigation_task: NavigationTask, contestants: List[Contestant]) -> set:
    """
    Which of [contestants] have flown by now. Called inside the run's transaction, after taking the lock the calculator takes
    to start a flight (the contest's row, see ContestantTrack.set_calculator_started): a calculator that starts later waits
    until the run has finished, and one that started earlier has committed and is seen here. A flight found here is left
    alone, so a run never deletes or moves a flight that began between the check and the write.
    """
    from display.models import Contest

    Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
    if not contestants:
        return set()
    fresh = _with_flown_annotations(
        Contestant.objects.filter(pk__in=[c.pk for c in contestants]).select_related("contestanttrack")
    )
    return {c.pk for c in fresh if has_flown(c)}


def _started_warning(contestants: List[Contestant]) -> List[str]:
    if not contestants:
        return []
    names = ", ".join(_flight_label(c) for c in contestants[:10]) + (", ..." if len(contestants) > 10 else "")
    return [
        f"{len(contestants)} flight{'s' if len(contestants) != 1 else ''} started after the check and "
        f"{'were' if len(contestants) != 1 else 'was'} left alone: {names}."
    ]


def flown_contestant_ids(navigation_task: NavigationTask) -> set:
    """The flights of the task that have flown (has_flown), found for all of them at once."""
    return {c.pk for c in scheduling_flights(navigation_task) if has_flown(c)}


def _own_tracker_id(contestant: Contestant) -> str:
    """The tracker the flight itself uses (not the team's registration, which may have changed since)."""
    if contestant.tracking_device == TRACKING_DEVICE:
        return contestant.tracker_device_id or ""
    crew = contestant.team.crew
    if contestant.tracking_device in (TRACKING_PILOT, TRACKING_PILOT_AND_COPILOT):
        return (crew.member1.app_tracking_id if crew.member1 else "") or ""
    if contestant.tracking_device == TRACKING_COPILOT and crew.member2:
        return crew.member2.app_tracking_id or ""
    return ""


def _usable_speed(contestant: Contestant) -> bool:
    return contestant.air_speed is not None and contestant.air_speed > 0


def _usable_wind(contestant: Contestant, air_speed: Optional[float] = None) -> bool:
    """The wind leaves a positive ground speed on every leg at [air_speed] (the flight's own by default)."""
    speed = contestant.air_speed if air_speed is None else air_speed
    return speed is not None and (contestant.wind_speed or 0) < speed


def _usable_start_offset(contestant: Contestant) -> bool:
    return contestant.minutes_to_starting_point is not None and contestant.minutes_to_starting_point >= 0


def _usable_own_values(contestant: Contestant) -> bool:
    """The flight's own speed, wind and minutes to the starting point can plan a flight."""
    return _usable_speed(contestant) and _usable_wind(contestant) and _usable_start_offset(contestant)


def _usable_own_tracker(contestant: Contestant) -> bool:
    if contestant.tracking_device == TRACKING_DEVICE:
        return bool(contestant.tracker_device_id)
    if contestant.tracking_device == TRACKING_COPILOT:
        return contestant.team.crew.member2 is not None
    return True


def _replacement_values(contestant: Contestant, contest_team: ContestTeam, navigation_task: NavigationTask) -> dict:
    """The fields of a flight that cannot be used as they are, with the team's and the task's values for them."""
    values = {}
    # Each value is replaced on its own. Speed and wind only together where their combination is what fails (a wind as
    # strong as the speed), because then it cannot be told which of the two is wrong; a bad speed alone takes the team's
    # speed, and the wind is kept when it is usable at that speed.
    if not _usable_speed(contestant):
        values["air_speed"] = contest_team.air_speed
        if not _usable_wind(contestant, contest_team.air_speed):
            values.update(wind_speed=navigation_task.wind_speed, wind_direction=navigation_task.wind_direction)
    elif not _usable_wind(contestant):
        values.update(
            air_speed=contest_team.air_speed,
            wind_speed=navigation_task.wind_speed,
            wind_direction=navigation_task.wind_direction,
        )
    if not _usable_start_offset(contestant):
        values["minutes_to_starting_point"] = navigation_task.minutes_to_starting_point
    if not _usable_own_tracker(contestant):
        values.update(
            tracking_service=contest_team.tracking_service,
            tracker_device_id=contest_team.tracker_device_id,
            tracking_device=contest_team.tracking_device,
        )
    return values


def _team_label(contest_team: ContestTeam) -> str:
    pilot = contest_team.team.crew.member1
    name = f"{pilot.first_name} {pilot.last_name}".strip() if pilot else "Unknown pilot"
    return f"{name} (new flight)"


@dataclass
class _Flight:
    """A team the run schedules, with the flight it has now (None for a new flight)."""

    contest_team: ContestTeam
    existing: Optional[Contestant]
    definition: TeamDefinition
    replaced: dict = field(default_factory=dict)  # fields of the existing flight that had to be replaced


def _build_flight(
    navigation_task: NavigationTask, contest_team: ContestTeam, existing: Optional[Contestant], cache: dict
) -> _Flight:
    """
    A flight that exists plans with its own speed, wind, starting point and tracker (a run does not overwrite them); a new
    flight takes the team's and the task's values.
    """
    replaced = {}
    if existing is None:
        speed, wind_speed, wind_direction = contest_team.air_speed, navigation_task.wind_speed, navigation_task.wind_direction
        minutes_to_starting_point = navigation_task.minutes_to_starting_point
        tracker_id, tracker_service = contest_team.get_tracker_id(), contest_team.tracking_service
        hint = None
    else:
        replaced = _replacement_values(existing, contest_team, navigation_task)
        speed = replaced.get("air_speed", existing.air_speed)
        wind_speed = replaced.get("wind_speed", existing.wind_speed)
        wind_direction = replaced.get("wind_direction", existing.wind_direction)
        minutes_to_starting_point = replaced.get("minutes_to_starting_point", existing.minutes_to_starting_point)
        if "tracking_device" in replaced:
            tracker_id, tracker_service = contest_team.get_tracker_id(), contest_team.tracking_service
        else:
            tracker_id, tracker_service = _own_tracker_id(existing), existing.tracking_service
        hint = existing.takeoff_time
    minutes = _flight_minutes(navigation_task, speed, wind_speed, wind_direction, minutes_to_starting_point, cache)
    team = contest_team.team
    definition = TeamDefinition(
        pk=contest_team.pk,
        flight_time=minutes,
        tracker_id=tracker_id or "",
        tracker_service=tracker_service,
        aircraft_registration=team.aeroplane.registration,
        member1=team.crew.member1.pk if team.crew.member1 else None,
        member2=team.crew.member2.pk if team.crew.member2 else None,
        frozen=False,
        start_time=None,
        label=_flight_label(existing) if existing is not None else _team_label(contest_team),
        hint_start_time=hint,
        air_speed=speed,
    )
    return _Flight(contest_team, existing, definition, replaced)


def _fixed_definition(
    navigation_task: NavigationTask, contestant: Contestant, cache: dict, resource_only: bool
) -> TeamDefinition:
    """A flight the run does not move, as a constraint: the flight's own times, speed and tracker."""
    minutes = None
    if _usable_own_values(contestant) and not contestant.adaptive_start:
        try:
            minutes = _flight_minutes(
                navigation_task,
                contestant.air_speed,
                contestant.wind_speed,
                contestant.wind_direction,
                contestant.minutes_to_starting_point,
                cache,
            )
        except ValidationError:
            minutes = None
    if minutes is None:
        minutes = max((contestant.finished_by_time - contestant.takeoff_time).total_seconds() / 60, 1)
    crew = contestant.team.crew
    return TeamDefinition(
        pk=-contestant.pk,
        flight_time=minutes,
        tracker_id=_own_tracker_id(contestant),
        tracker_service=contestant.tracking_service,
        aircraft_registration=contestant.team.aeroplane.registration,
        member1=crew.member1.pk if crew.member1 else None,
        member2=crew.member2.pk if crew.member2 else None,
        frozen=True,
        start_time=contestant.takeoff_time,
        label=_flight_label(contestant),
        resource_only=resource_only,
        tracker_window=(contestant.tracker_start_time, contestant.finished_by_time),
    )


def _make_plan(
    deletions: List[Tuple[Contestant, str]],
    retimed: List[Tuple[_Flight, datetime.datetime]],
    created: List[Tuple[_Flight, datetime.datetime]],
    fixed: List[Contestant],
    include_self_booked: bool,
) -> SchedulePlan:
    plan = SchedulePlan()
    for contestant, reason in sorted(deletions, key=lambda item: (item[0].takeoff_time, item[0].pk)):
        plan.deletions.append(
            {
                "contestant": contestant.pk,
                "label": _flight_label(contestant),
                "contestant_number": contestant.contestant_number,
                "takeoff_time": contestant.takeoff_time.isoformat(),
                "reason": reason,
                "reason_text": DELETE_REASON_TEXT[reason],
            }
        )
    for flight, takeoff in retimed:
        if flight.existing.takeoff_time.replace(microsecond=0) == takeoff:
            continue
        plan.retimed.append(
            {
                "contestant": flight.existing.pk,
                "label": _flight_label(flight.existing),
                "contestant_number": flight.existing.contestant_number,
                "old_takeoff_time": flight.existing.takeoff_time.isoformat(),
                "new_takeoff_time": takeoff.isoformat(),
            }
        )
    plan.retimed.sort(key=lambda item: item["new_takeoff_time"])
    for flight, takeoff in created:
        plan.created.append(
            {
                "contest_team": flight.contest_team.pk,
                "label": _team_label(flight.contest_team),
                "new_takeoff_time": takeoff.isoformat(),
            }
        )
    plan.created.sort(key=lambda item: item["new_takeoff_time"])
    for contestant in fixed:
        if has_flown(contestant):
            plan.kept_flown.append(
                {
                    "contestant": contestant.pk,
                    "label": _flight_label(contestant),
                    "takeoff_time": contestant.takeoff_time.isoformat(),
                }
            )
    if not include_self_booked:
        for contestant in fixed:
            if contestant.self_registered and not (contestant.schedule_locked or has_flown(contestant)):
                plan.kept_self_booked.append(
                    {
                        "contestant": contestant.pk,
                        "label": _flight_label(contestant),
                        "takeoff_time": contestant.takeoff_time.isoformat(),
                    }
                )
    # What was shown, in a canonical form: the flights deleted; every flight of the run with its time now and its time after
    # (also one that stays where it is: the same flight moving when the run is made is not what was confirmed); the flights
    # made, with their times; and the flights that are kept as they are.
    payload = {
        "deletions": sorted([c.pk, c.takeoff_time.isoformat(), reason] for c, reason in deletions),
        "flights": sorted(
            [flight.existing.pk, flight.existing.takeoff_time.isoformat(), takeoff.isoformat()] for flight, takeoff in retimed
        ),
        "created": sorted([flight.contest_team.pk, takeoff.isoformat()] for flight, takeoff in created),
        "kept": sorted(
            [c.pk, c.takeoff_time.isoformat(), has_flown(c), c.schedule_locked, c.self_registered] for c in fixed
        ),
    }
    plan.fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return plan


def _check_confirmation(plan: SchedulePlan, confirmed_fingerprint: Optional[str], require: bool = False) -> None:
    """
    A run that deletes (or, with require, one that moves flights) needs the fingerprint of the plan that was shown; one that is
    sent must match the plan this run makes: the deletions, the times of every flight it moves or makes, and the flights it
    keeps. Nothing has been written when this refuses; plan is then what the run would do now.
    """
    if confirmed_fingerprint:
        if confirmed_fingerprint.strip().lower() != plan.fingerprint:
            raise SchedulePlanChanged(
                "This run would not do what was shown to you (something changed in between). Look at what it does now and "
                "confirm it again.",
                plan,
            )
    elif plan.deletions or (require and plan.needs_confirmation):
        raise SchedulePlanChanged(
            f"This run would change {len(plan.deletions) + len(plan.retimed)} flights"
            f"{f', {len(plan.deletions)} of them deleting them' if plan.deletions else ''}. Check the run first and "
            "confirm what it lists.",
            plan,
        )


def _delete_only(
    navigation_task: NavigationTask,
    deletions: List[Tuple[Contestant, str]],
    fixed: List[Contestant],
    first_takeoff_time: datetime.datetime,
    include_self_booked: bool,
    dry_run: bool,
    confirmed_fingerprint: Optional[str],
) -> ScheduleResult:
    """No team is ticked: every flight the run may touch after Reschedule From is deleted."""
    plan = _make_plan(deletions, [], [], fixed, include_self_booked)
    if dry_run:
        return ScheduleResult(True, plan=plan)
    _check_confirmation(plan, confirmed_fingerprint)
    with transaction.atomic():
        started = _started_since_the_check(navigation_task, [c for c, _ in deletions])
        for contestant, _reason in deletions:
            if contestant.pk not in started:
                contestant.delete()
        _remember_schedule_start(navigation_task, first_takeoff_time)
    return ScheduleResult(True, [], [], _started_warning([c for c, _ in deletions if c.pk in started]), plan=plan)


def schedule_and_create_contestants_navigation_tasks(
    navigation_task: NavigationTask,
    contest_teams_pks: List[int],
    first_takeoff_time: datetime.datetime,
    tracker_leadtime_minutes: int,
    aircraft_switch_time_minutes: int,
    tracker_switch_time: int,
    minimum_start_interval: int,
    minimum_finish_interval: int,
    crew_switch_time: int,
    next_takeoff_time: datetime.datetime = None,
    include_self_booked: bool = False,
    dry_run: bool = False,
    confirmed_fingerprint: Optional[str] = None,
) -> ScheduleResult:
    """
    Plans the schedule (nothing is written), then, unless this is a dry run, makes it.

    What a run does, flight by flight (never to a flight that has a track, a score, or has started, whatever is ticked):

    - flights that end before Reschedule From are left alone (but their aircraft, crew and tracker still count when the
      first take-off is soon after they land);
    - locked flights, flights the pilots booked themselves (unless include_self_booked) and flights with an adaptive start
      keep their times and are constraints;
    - the other flights of a ticked team: the earliest is re-timed, any other is deleted;
    - the other flights of an unticked team are deleted;
    - a ticked team with no flight gets a new one.

    A run that deletes something is only made when confirmed_fingerprint is that of the plan a dry run returned.
    """
    if next_takeoff_time is None:
        next_takeoff_time = first_takeoff_time
    if tracker_switch_time < tracker_leadtime_minutes:
        # Equal is fine (the solver keeps the larger of the two apart); the form and the API check this first.
        raise ValidationError(
            f"The tracker lead time ({tracker_leadtime_minutes} minutes) must be at most the tracker switch time "
            f"({tracker_switch_time} minutes)."
        )

    # contest= scoping is deliberate: contest_teams_pks is client-supplied (only coerced to ints by
    # _normalize_contest_team_ids, no ownership check), so without this an organiser could pull another contest's team -
    # and its tracker_device_id - into this task.
    selected_contest_teams = list(
        ContestTeam.objects.filter(pk__in=contest_teams_pks, contest=navigation_task.contest)
        .select_related("team__crew__member1", "team__crew__member2", "team__aeroplane")
        .order_by("pk")
    )
    selected_team_ids = {ct.team_id for ct in selected_contest_teams}

    # 1. Sort every flight of the task into what the run may and may not do with it.
    history, fixed, deletions = [], [], []
    movable_by_team = {}
    team_done = set()  # ticked teams that already have a locked flight after Reschedule From
    for contestant in scheduling_flights(navigation_task):
        if contestant.finished_by_time < first_takeoff_time:
            history.append(contestant)
        elif (
            contestant.schedule_locked
            or has_flown(contestant)
            or contestant.adaptive_start
            or (contestant.self_registered and not include_self_booked)
        ):
            fixed.append(contestant)
            if contestant.schedule_locked or has_flown(contestant):
                team_done.add(contestant.team_id)
        elif contestant.team_id in selected_team_ids:
            movable_by_team.setdefault(contestant.team_id, []).append(contestant)
        else:
            deletions.append((contestant, DELETE_TEAM_UNTICKED))

    if not selected_contest_teams:
        return _delete_only(
            navigation_task, deletions, fixed, first_takeoff_time, include_self_booked, dry_run, confirmed_fingerprint
        )

    flights: List[_Flight] = []
    cache = {}
    for contest_team in selected_contest_teams:
        own = movable_by_team.get(contest_team.team_id, [])
        if contest_team.team_id in team_done:
            deletions.extend((c, DELETE_EXTRA_FLIGHT) for c in own)
            continue
        deletions.extend((c, DELETE_EXTRA_FLIGHT) for c in own[1:])
        flights.append(_build_flight(navigation_task, contest_team, own[0] if own else None, cache))

    # 2. Everything the solver must respect: the locked flights as they are, and the flights before Reschedule From that
    # are still using their aircraft, crew or tracker when the first flight takes off.
    definitions = [flight.definition for flight in flights]
    definitions.extend(_fixed_definition(navigation_task, c, cache, resource_only=False) for c in fixed)
    largest_switch = max(
        aircraft_switch_time_minutes,
        crew_switch_time,
        tracker_switch_time,
        tracker_leadtime_minutes + tracking_window.FINISH_MARGIN_MINUTES,
    )
    for contestant in history:
        definition = _fixed_definition(navigation_task, contestant, cache, resource_only=True)
        # A flight can hold its tracker until its stored finished-by time, later than it lands
        end = max(
            definition.start_time + datetime.timedelta(minutes=definition.flight_time), contestant.finished_by_time
        )
        if end + datetime.timedelta(minutes=largest_switch) > next_takeoff_time:
            definitions.append(definition)

    # One click is a check and a run, and each would search for up to the whole time budget. The check keeps what the solver
    # found, keyed by everything the solver was given (every flight, constraint and setting), and the run that follows
    # applies it instead of searching again. Any change in between (another flight, other settings) is another key.
    solver_settings = [
        next_takeoff_time.isoformat(),
        minimum_start_interval,
        minimum_finish_interval,
        aircraft_switch_time_minutes,
        tracker_leadtime_minutes,
        tracker_switch_time,
        crew_switch_time,
    ]
    solution_key = _solution_key(definitions, solver_settings)
    cached = None if dry_run else _cached_solution(solution_key)
    if cached is not None:
        for definition in definitions:
            if not definition.frozen:
                definition.start_slot = cached["slots"][str(definition.pk)]
                definition.start_time = next_takeoff_time + datetime.timedelta(minutes=definition.start_slot)
        solved_teams = definitions
        solver_notes = cached["notes"]
    else:
        logger.debug("Initiating solver")
        solver = Solver(
            next_takeoff_time,
            definitions,
            minimum_start_interval=minimum_start_interval,
            minimum_finish_interval=minimum_finish_interval,
            aircraft_switch_time=aircraft_switch_time_minutes,
            # The tracker is needed from the lead time before take-off until the margin after the landing
            tracker_start_lead_time=tracker_leadtime_minutes + tracking_window.FINISH_MARGIN_MINUTES,
            tracker_switch_time=tracker_switch_time,
            crew_switch_time=crew_switch_time,
            tracker_finish_margin=tracking_window.FINISH_MARGIN_MINUTES,
        )
        logger.debug("Running solver")
        solved_teams = solver.schedule_teams()
        if len(solved_teams) == 0:
            return ScheduleResult(False, list(solver.optimisation_messages))
        solver_notes = list(solver.notes)
        if dry_run:
            _remember_solution(
                solution_key,
                {"slots": {str(t.pk): t.start_slot for t in solved_teams if not t.frozen}, "notes": solver_notes},
            )

    # 3. The plan.
    solved_by_pk = {team.pk: team for team in solved_teams}
    retimed, created = [], []
    for flight in flights:
        flight.definition = solved_by_pk[flight.contest_team.pk]
        takeoff = _whole_second_utc(flight.definition.start_time)
        (created if flight.existing is None else retimed).append((flight, takeoff))
    plan = _make_plan(deletions, retimed, created, fixed, include_self_booked)
    notes = list(solver_notes)
    replaced = [flight.existing for flight, _ in retimed if flight.replaced]
    if replaced:
        notes.append(
            f"{len(replaced)} flight{'s' if len(replaced) != 1 else ''} had an air speed, wind or tracker the scheduler "
            "could not use, and got the team's and the task's values instead: "
            + ", ".join(_flight_label(c) for c in replaced[:10])
            + (", ..." if len(replaced) > 10 else "")
            + "."
        )

    if dry_run:
        rows = [
            (
                flight.definition.label,
                takeoff,
                flight.definition.start_time + datetime.timedelta(minutes=flight.definition.flight_time),
            )
            for flight, takeoff in retimed + created
        ]
        warnings = _late_flight_warnings(navigation_task, rows)
        warnings.extend(_planned_overlap_warnings(navigation_task, retimed + created, tracker_leadtime_minutes))
        return ScheduleResult(True, [], notes, warnings, plan=plan)
    _check_confirmation(plan, confirmed_fingerprint)

    # 4. Make it.
    with transaction.atomic():
        started = _started_since_the_check(
            navigation_task, [c for c, _ in deletions] + [f.existing for f, _ in retimed]
        )
        for contestant, _reason in deletions:
            if contestant.pk not in started:
                contestant.delete()
        # Numbers: a flight that exists keeps its number; new flights get the lowest free numbers in take-off order.
        used_numbers = set(navigation_task.contestant_set.values_list("contestant_number", flat=True))
        next_number = 1

        def _next_free_number() -> int:
            nonlocal next_number
            while next_number in used_numbers:
                next_number += 1
            used_numbers.add(next_number)
            return next_number

        scheduled_landings = {}
        for flight, takeoff in sorted(retimed + created, key=lambda item: (item[1], item[0].contest_team.pk)):
            contest_team, definition = flight.contest_team, flight.definition
            landing = definition.start_time + datetime.timedelta(minutes=definition.flight_time)
            tracker_start = tracking_window.tracker_start_time(takeoff, tracker_leadtime_minutes)
            finished_by = tracking_window.finished_by_time(takeoff + datetime.timedelta(minutes=definition.flight_time))
            if flight.existing is not None:
                if flight.existing.pk in started:
                    continue
                contestant = flight.existing
                contestant.takeoff_time = takeoff
                contestant.tracker_start_time = tracker_start
                contestant.finished_by_time = finished_by
                for name, value in flight.replaced.items():
                    setattr(contestant, name, value)
                contestant.save()
                ContestantTaskCompiler(contestant).compile_keeping_declaration(
                    _build_default_declaration_payload(navigation_task)
                )
            else:
                contestant = Contestant.objects.create(
                    takeoff_time=takeoff,
                    finished_by_time=finished_by,
                    air_speed=contest_team.air_speed,
                    wind_speed=navigation_task.wind_speed,
                    wind_direction=navigation_task.wind_direction,
                    team=contest_team.team,
                    minutes_to_starting_point=navigation_task.minutes_to_starting_point,
                    navigation_task=navigation_task,
                    tracking_service=contest_team.tracking_service,
                    tracker_device_id=contest_team.tracker_device_id,
                    tracking_device=contest_team.tracking_device,
                    tracker_start_time=tracker_start,
                    contestant_number=_next_free_number(),
                )
                ContestantTaskCompiler(contestant).compile(
                    declaration_payload=_build_default_declaration_payload(navigation_task),
                    force=True,
                )
            scheduled_landings[contestant.pk] = landing

        _remember_schedule_start(navigation_task, first_takeoff_time)

    # Everything has its final time and number now: look for clashes with other tasks and for flights that end after
    # the task does.
    scheduled = list(navigation_task.contestant_set.filter(pk__in=scheduled_landings))
    warnings = _started_warning(
        [c for c, _ in deletions if c.pk in started] + [f.existing for f, _ in retimed if f.existing.pk in started]
    )
    warnings.extend(_overlap_warnings(navigation_task, scheduled))
    warnings.extend(
        _finish_time_warnings(navigation_task, scheduled, _planned_landings(scheduled, scheduled_landings))
    )
    return ScheduleResult(True, [], notes, warnings, plan=plan)


def _flight_label(contestant: Contestant) -> str:
    pilot = contestant.team.crew.member1
    name = f"{pilot.first_name} {pilot.last_name}".strip() if pilot else "Unknown pilot"
    return f"{name} (#{contestant.contestant_number})"


def _format_local(navigation_task: NavigationTask, moment: datetime.datetime) -> str:
    return moment.astimezone(navigation_task.contest.time_zone).strftime("%Y-%m-%d %H:%M")


def _overlap_warnings(navigation_task: NavigationTask, contestants: List[Contestant]) -> List[str]:
    """
    One message per flight and other task that uses the same pilot, aircraft or tracker at an overlapping time.
    Flights of this task are not compared with each other: the solver has just separated those by its own rules.
    """
    time_zone = navigation_task.contest.time_zone
    warnings = []
    for contestant in contestants:
        for overlap in contestant.get_overlapping_tasks(other_tasks_only=True):
            names = {
                "Aircraft collision": f"the aircraft {contestant.team.aeroplane.registration}",
                "Tracker collision": f"the tracker {', '.join(t for t in contestant.get_tracker_ids() if t)}",
                "Pilot collision": f"the pilot {contestant.team.crew.member1}",
                "Copilot collision": f"the copilot {contestant.team.crew.member2}",
            }
            # Each kind of conflict has its own interval: the other task's flights can differ in time.
            parts = []
            for reason, name in names.items():
                if reason in overlap["reasons"]:
                    start, end = overlap["reason_intervals"][reason]
                    parts.append(f"{name} between {start.astimezone(time_zone):%H:%M} and {end.astimezone(time_zone):%H:%M}")
            other_task = overlap["task"]
            warnings.append(
                f"{_flight_label(contestant)}: also used in the task \"{other_task.name}\" of the contest "
                f"\"{other_task.contest.name}\": {'; '.join(parts)} ({time_zone})."
            )
    return warnings


def _planned_landings(contestants: List[Contestant], solver_landings: dict) -> dict:
    """
    When each flight lands, for the finish-time warning. A flight with a compiled task configuration (a kept
    declaration, for example in contract navigation, sets its own timing) uses the compiled landing; the solver's
    route-derived duration is the fallback.
    """
    landings = {}
    for contestant in contestants:
        landing = solver_landings[contestant.pk]
        configuration = getattr(contestant, "contestanttaskconfiguration", None)
        if configuration is not None and configuration.is_valid and configuration.compiled_gate_times_payload:
            landing = contestant.landing_time
        landings[contestant.pk] = landing
    return landings


def _finish_time_warnings(
    navigation_task: NavigationTask,
    contestants: List[Contestant],
    landings: dict,
    maximum_listed: int = 15,
) -> List[str]:
    """The scheduler does not stop at the task's finish time; say which flights land after it and by how much."""
    rows = [
        (_flight_label(c), c.takeoff_time, landings[c.pk])
        for c in sorted(contestants, key=lambda c: c.takeoff_time)
        if landings[c.pk] > navigation_task.finish_time
    ]
    return _late_flight_warnings(navigation_task, rows, maximum_listed)


def _late_flight_warnings(
    navigation_task: NavigationTask,
    rows: List[Tuple[str, datetime.datetime, datetime.datetime]],
    maximum_listed: int = 15,
) -> List[str]:
    """rows: (what to call the flight, take-off, landing)."""
    late = []
    for label, takeoff, landing in sorted(rows, key=lambda row: row[1]):
        minutes_late = (landing - navigation_task.finish_time).total_seconds() / 60
        if minutes_late > 0:
            late.append((label, landing, math.ceil(minutes_late)))
    if not late:
        return []
    time_zone = navigation_task.contest.time_zone
    warnings = [
        f"{len(late)} flight{'s are' if len(late) != 1 else ' is'} scheduled to land after the task's finish time "
        f"({_format_local(navigation_task, navigation_task.finish_time)} {time_zone}). The schedule is not limited by "
        "it; change the task's finish time, or use shorter intervals or fewer teams."
    ]
    for label, landing, minutes_late in late[:maximum_listed]:
        hours, minutes = divmod(minutes_late, 60)
        by = f"{hours} h {minutes} min" if hours else f"{minutes} min"
        warnings.append(f"{label} lands at {_format_local(navigation_task, landing)}, {by} late.")
    if len(late) > maximum_listed:
        warnings.append(f"... and {len(late) - maximum_listed} more flights.")
    return warnings


def _planned_overlap_warnings(
    navigation_task: NavigationTask, planned: List[Tuple[_Flight, datetime.datetime]], lead_minutes: int
) -> List[str]:
    """
    The clashes with other tasks a plan would make, for the preview: the same aircraft, pilot, copilot or tracker in a
    flight of another task whose tracking window overlaps the planned one. (After the run the saved flights are checked
    by _overlap_warnings, which says the same with the exact times.)
    """
    time_zone = navigation_task.contest.time_zone
    warnings = []
    for flight, takeoff in planned:
        definition = flight.definition
        start = tracking_window.tracker_start_time(takeoff, lead_minutes)
        end = tracking_window.finished_by_time(takeoff + datetime.timedelta(minutes=definition.flight_time))
        crew = flight.contest_team.team.crew
        who = Q(team__aeroplane=flight.contest_team.team.aeroplane)
        for person in (crew.member1, crew.member2):
            if person is not None:
                who |= Q(team__crew__member1=person) | Q(team__crew__member2=person)
        # The same physical tracker, whoever flies with it: the identity the saved flights are checked by (Contestant.
        # get_overlapping_tasks: the tracking service and the device id)
        if getattr(definition, "tracker_id", None):
            who |= Q(tracking_service=definition.tracker_service, tracker_device_id=definition.tracker_id)
        others = (
            Contestant.objects.filter(who, tracker_start_time__lte=end, finished_by_time__gte=start)
            .exclude(navigation_task=navigation_task)
            .select_related("navigation_task__contest")
        )
        seen = set()
        for other in others:
            if other.navigation_task_id in seen:
                continue
            seen.add(other.navigation_task_id)
            warnings.append(
                f"{definition.label}: also used in the task \"{other.navigation_task.name}\" of the contest "
                f"\"{other.navigation_task.contest.name}\" at {other.takeoff_time.astimezone(time_zone):%H:%M} "
                f"({time_zone})."
            )
    return warnings
