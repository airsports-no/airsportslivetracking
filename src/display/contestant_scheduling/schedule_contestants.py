import datetime
import logging
import math
from dataclasses import dataclass, field
from typing import List, Tuple

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import transaction
from django.db.models import Q

from display.utilities.calculate_gate_times import calculate_and_get_relative_gate_times
from display.contestant_scheduling.contestant_scheduler import TeamDefinition, Solver
from display.models import NavigationTask, ContestTeam, Contestant
from display.services.contestant_task_compiler import ContestantTaskCompiler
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
) -> Tuple[bool, List[str]]:
    """Run the scheduler; returns (success, every message: refusal reasons, notes and warnings)."""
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
) -> ScheduleResult:
    if next_takeoff_time is None:
        next_takeoff_time = first_takeoff_time
    if LANDING in navigation_task.scorecard.task_type:
        with transaction.atomic():
            success, messages = schedule_and_create_contestants_landing_task(
                navigation_task,
                contest_teams_pks,
                first_takeoff_time,
                tracker_leadtime_minutes,
                aircraft_switch_time_minutes,
                tracker_switch_time,
                minimum_start_interval,
                crew_switch_time,
                next_takeoff_time,
            )
            if success:
                _remember_schedule_start(navigation_task, first_takeoff_time)
        return ScheduleResult(success, [] if success else messages)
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
    )


def schedule_and_create_contestants_landing_task(
    navigation_task: NavigationTask,
    contest_teams_pks: List[int],
    first_takeoff_time: datetime.datetime,
    tracker_leadtime_minutes: int,
    aircraft_switch_time_minutes: int,
    tracker_switch_time: int,
    minimum_start_interval: int,
    crew_switch_time: int,
    next_takeoff_time: datetime.datetime = None,
) -> Tuple[bool, List[str]]:
    # contest= scoping is deliberate: contest_teams_pks is client-supplied (only coerced to
    # ints by _normalize_contest_team_ids, no ownership check), so without this an organiser
    # could pull another contest's team - and its tracker_device_id - into this task.
    selected_contest_teams = ContestTeam.objects.filter(pk__in=contest_teams_pks, contest=navigation_task.contest)

    # Numbers by list position (index + 1) collided with any contestant already in the
    # task for a team NOT in the current selection (e.g. a mixed re-run: some teams
    # already scheduled, some new) - raising IntegrityError on the (navigation_task,
    # contestant_number) unique constraint. Track every number already in use across the
    # whole task instead, and hand out the next free one to each newly-created contestant.
    used_numbers = set(navigation_task.contestant_set.values_list("contestant_number", flat=True))
    next_number = 1

    for contest_team in selected_contest_teams:
        try:
            contestant = navigation_task.contestant_set.get(team=contest_team.team)
            contestant.takeoff_time = next_takeoff_time
            contestant.finished_by_time = navigation_task.finish_time
            contestant.tracker_start_time = navigation_task.start_time
            contestant.save()
            ContestantTaskCompiler(contestant).compile_keeping_declaration(
                _build_default_declaration_payload(navigation_task)
            )
        except ObjectDoesNotExist:
            while next_number in used_numbers:
                next_number += 1
            used_numbers.add(next_number)
            contestant = Contestant.objects.create(
                takeoff_time=next_takeoff_time,
                finished_by_time=navigation_task.finish_time,
                air_speed=contest_team.air_speed,
                wind_speed=navigation_task.wind_speed,
                wind_direction=navigation_task.wind_direction,
                team=contest_team.team,
                minutes_to_starting_point=navigation_task.minutes_to_starting_point,
                navigation_task=navigation_task,
                tracking_service=contest_team.tracking_service,
                tracker_device_id=contest_team.tracker_device_id,
                tracking_device=contest_team.tracking_device,
                tracker_start_time=navigation_task.start_time,
                contestant_number=next_number,
            )
            ContestantTaskCompiler(contestant).compile(
                declaration_payload=_build_default_declaration_payload(navigation_task),
                force=True,
            )
    return True, []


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
) -> ScheduleResult:
    optimisation_messages = []

    # 1. Identify Existing Locked Contestants (Immutable)
    locked_contestants = navigation_task.contestant_set.filter(
        Q(schedule_locked=True) | Q(contestanttrack__calculator_started=True), finished_by_time__gte=first_takeoff_time
    )

    # 2. Clean up Unlocked Contestants (Mutable)
    # Delete contestants that are NOT locked and are scheduled AFTER the first takeoff time.
    # The scheduling process owns everything after this point.
    # We also need to remove contestants whose teams are no longer in the selected list, unless they are locked.

    mutable_contestants = navigation_task.contestant_set.filter(
        finished_by_time__gte=first_takeoff_time, schedule_locked=False, contestanttrack__calculator_started=False
    )

    # Also delete contestants for unselected teams if they are not locked, regardless of time?
    # The requirement says: "Contestants and that belonged to a contest team that is not selected must be deleted."
    # AND "Contestants that finish after the first take off time with schedule_locked=False are subject to the scheduling algorithm."
    # Let's interpret this as:
    # - Locked contestants are kept no matter what.
    # - Contestants taking off BEFORE first_takeoff_time are kept (historical/fixed).
    # - Contestants taking off AFTER first_takeoff_time and NOT locked are cleared and re-scheduled.

    # However, we also need to handle the case where a team is DESELECTED.
    # If a team is not in contest_teams_pks, its future unlocked contestant should be gone (handled by delete above).
    # But what if it had a contestant BEFORE the start time? The prompt implies "scheduling process owns everything that happens after the first take off time".
    # So we leave "past" contestants alone.

    # contest= scoping is deliberate - see the comment on the equivalent line in
    # schedule_and_create_contestants_landing_task above.
    selected_contest_teams = ContestTeam.objects.filter(pk__in=contest_teams_pks, contest=navigation_task.contest)
    if not selected_contest_teams.exists():
        with transaction.atomic():
            mutable_contestants.delete()
            _remember_schedule_start(navigation_task, first_takeoff_time)
        return ScheduleResult(True)

    mutable_contestants = list(mutable_contestants)
    # Locked before this run. Compiling a re-timed contestant that keeps a valid declaration locks it, which must not
    # make it keep the temporary number it gets below.
    locked_before_run = set(navigation_task.contestant_set.filter(schedule_locked=True).values_list("pk", flat=True))
    # Teams to be scheduled are the selected teams.
    # Some of these teams might already have a LOCKED contestant in the future window (though user shouldn't select them if they want new schedule, or maybe the system should handle it).
    # If a team has a locked contestant, we probably shouldn't schedule another one for it in the same window?
    # For simplicity, the scheduler generates a slot. If a team is "frozen", it uses that slot.
    # Here, "frozen" maps to "schedule_locked".

    # Include locked contestants as "frozen" teams in the scheduler
    # We need to map them back to ContestTeams to include them in the constraints

    # A team might be in selected_contest_teams OR it might be associated with a locked contestant.
    # We need to consider ALL relevant teams for constraint checking.

    teams_to_process = {}  # Map team_pk -> (ContestTeam, existing_contestant or None)

    # Add selected teams (that need new or updated scheduling)
    for ct in selected_contest_teams:
        teams_to_process[ct.pk] = (ct, None)

    # Add locked contestants (as frozen constraints)
    # Only consider locked contestants that overlap with our scheduling window?
    # Or all locked contestants to ensure no resource conflicts?
    # Safer to include all locked contestants that effectively "exist" during the scheduling period.
    # Ideally, the scheduler handles the entire timeline, but here we are inserting into a window.
    # The constraints (aircraft, crew) must hold against ALL existing locked contestants.

    for contestant in locked_contestants:
        # If this contestant is far in the past, maybe it doesn't matter?
        # But for safety, let's include them.
        # Note: The scheduler assumes a single start time (first_takeoff_time).
        # Frozen teams with start_time < first_takeoff_time might cause issues with negative slots if not handled.
        # But we can just pass their fixed start time.

        try:
            ct = ContestTeam.objects.get(contest=navigation_task.contest, team=contestant.team)
        except ContestTeam.DoesNotExist:
            # The team's registration was removed from the contest after this contestant
            # was locked in. Its ContestTeam-derived defaults (air_speed etc.) no longer
            # exist to build a constraint from, so it can't be included as a frozen team -
            # skip it rather than 500ing the whole scheduling request for every other team.
            logger.warning(
                f"Skipping locked contestant {contestant} in scheduling: its team's ContestTeam "
                f"registration for contest {navigation_task.contest} no longer exists."
            )
            continue
        # If this team was also selected, the locked contestant takes precedence?
        # Or does "selected" mean "I want to schedule a NEW flight"?
        # Usually, one team = one contestant per task.
        # So if a team has a locked contestant, it is "done" and acts as a constraint.
        teams_to_process[ct.pk] = (ct, contestant)

    if tracker_switch_time < tracker_leadtime_minutes:
        # Equal is fine (the solver keeps the larger of the two apart); the form and the API check this first.
        raise ValidationError(
            f"The tracker lead time ({tracker_leadtime_minutes} minutes) must be at most the tracker switch time "
            f"({tracker_switch_time} minutes)."
        )

    team_definitions = []
    mutable_by_team = {c.team_id: c for c in mutable_contestants}

    for pk, (contest_team, existing_contestant) in teams_to_process.items():
        # Determine parameters
        speed = contest_team.air_speed
        # Use contestant's speed if it exists and differs?
        if existing_contestant:
            speed = existing_contestant.air_speed

        gate_times = calculate_and_get_relative_gate_times(
            navigation_task.route, speed, navigation_task.wind_speed, navigation_task.wind_direction
        )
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
            datetime.timedelta(minutes=navigation_task.minutes_to_starting_point + navigation_task.minutes_to_landing)
            + flight_duration
        )

        frozen = False
        start_time = None
        hint_start_time = None
        label = None

        if existing_contestant:
            frozen = True
            # We must use the contestant's actual takeoff time
            # The scheduler expects timezone aware datetime if we give it one?
            # Or naive? Solver uses self.first_takeoff_time which is aware.
            start_time = existing_contestant.takeoff_time
            label = _flight_label(existing_contestant)
        elif contest_team.team_id in mutable_by_team:
            # Start the search from the schedule the team has now.
            hint_start_time = mutable_by_team[contest_team.team_id].takeoff_time

        team_definitions.append(
            TeamDefinition(
                pk=contest_team.pk,
                flight_time=duration.total_seconds() / 60,
                tracker_id=contest_team.get_tracker_id(),
                tracker_service=contest_team.tracking_service,
                aircraft_registration=contest_team.team.aeroplane.registration,
                member1=contest_team.team.crew.member1.pk if contest_team.team.crew.member1 else None,
                member2=contest_team.team.crew.member2.pk if contest_team.team.crew.member2 else None,
                frozen=frozen,
                start_time=start_time,
                label=label,
                hint_start_time=hint_start_time,
            )
        )

    logger.debug("Initiating solver")
    solver = Solver(
        next_takeoff_time,
        team_definitions,
        minimum_start_interval=minimum_start_interval,
        minimum_finish_interval=minimum_finish_interval,
        aircraft_switch_time=aircraft_switch_time_minutes,
        tracker_start_lead_time=tracker_leadtime_minutes,
        tracker_switch_time=tracker_switch_time,
        crew_switch_time=crew_switch_time,
    )
    logger.debug("Running solver")
    solved_teams = solver.schedule_teams()
    optimisation_messages.extend(solver.optimisation_messages)

    if len(solved_teams) == 0:
        return ScheduleResult(False, optimisation_messages)

    with transaction.atomic():
        # Create or Update contestants based on solution
        # Only process teams that were NOT frozen (i.e., the ones we wanted to schedule)

        # Sort results by start time for numbering
        solved_teams.sort(key=lambda t: t.start_time)

        # Temporary numbers below (overwritten by the real renumbering pass further down) used
        # to just count up from 10001 - if a locked/frozen contestant on this task already held
        # a number in that range (from history, or a manual edit), the very first new contestant
        # collided with it and raised IntegrityError on the (navigation_task, contestant_number)
        # unique constraint (Sentry PYTHON-DJANGO-17), deterministically on every retry. Mirrors
        # the used_numbers approach schedule_and_create_contestants_landing_task already uses.
        used_numbers = set(navigation_task.contestant_set.values_list("contestant_number", flat=True))
        next_temp_number = 10001

        def _next_free_temp_number() -> int:
            nonlocal next_temp_number
            while next_temp_number in used_numbers:
                next_temp_number += 1
            number = next_temp_number
            used_numbers.add(number)
            next_temp_number += 1
            return number

        # Every flight this run created or re-timed (pk -> when it lands). All of them must end with a real number,
        # whatever their times are relative to "Reschedule From".
        scheduled_landings = {}

        for team_def in solved_teams:
            contest_team = ContestTeam.objects.get(pk=team_def.pk)

            # Calculate times
            tracking_start_time = (
                (team_def.start_time - datetime.timedelta(minutes=tracker_leadtime_minutes))
                .replace(microsecond=0)
                .astimezone(datetime.timezone.utc)
            )

            tracking_finish_time = (
                (
                    team_def.start_time
                    + datetime.timedelta(minutes=team_def.flight_time + tracker_switch_time - tracker_leadtime_minutes)
                )
                .replace(microsecond=0)
                .astimezone(datetime.timezone.utc)
            )

            takeoff_time = team_def.start_time.replace(microsecond=0).astimezone(datetime.timezone.utc)

            if team_def.frozen:
                # Locked contestant, leave alone
                pass
            else:
                # Check if we can reuse a mutable contestant
                contestant = None
                if mutable_contestants:
                    try:
                        index = [i for i, c in enumerate(mutable_contestants) if c.team == contest_team.team][0]
                        contestant = mutable_contestants.pop(index)
                        # Update existing contestant
                        contestant.takeoff_time = takeoff_time
                        contestant.finished_by_time = tracking_finish_time
                        contestant.air_speed = contest_team.air_speed
                        contestant.wind_speed = navigation_task.wind_speed
                        contestant.wind_direction = navigation_task.wind_direction
                        contestant.team = contest_team.team
                        contestant.minutes_to_starting_point = navigation_task.minutes_to_starting_point
                        # navigation_task remains same
                        contestant.tracking_service = contest_team.tracking_service
                        contestant.tracker_device_id = contest_team.tracker_device_id
                        contestant.tracking_device = contest_team.tracking_device
                        contestant.tracker_start_time = tracking_start_time
                        contestant.contestant_number = _next_free_temp_number()  # Temporary large number
                        contestant.save()
                        ContestantTaskCompiler(contestant).compile_keeping_declaration(
                            _build_default_declaration_payload(navigation_task)
                        )
                        contestant.reset_gate_times()

                    except IndexError:
                        contestant = None
                if not contestant:
                    # Create new contestant
                    contestant = Contestant.objects.create(
                        takeoff_time=takeoff_time,
                        finished_by_time=tracking_finish_time,
                        air_speed=contest_team.air_speed,
                        wind_speed=navigation_task.wind_speed,
                        wind_direction=navigation_task.wind_direction,
                        team=contest_team.team,
                        minutes_to_starting_point=navigation_task.minutes_to_starting_point,
                        navigation_task=navigation_task,
                        tracking_service=contest_team.tracking_service,
                        tracker_device_id=contest_team.tracker_device_id,
                        tracking_device=contest_team.tracking_device,
                        tracker_start_time=tracking_start_time,
                        contestant_number=_next_free_temp_number(),  # Temporary large number
                    )
                    ContestantTaskCompiler(contestant).compile(
                        declaration_payload=_build_default_declaration_payload(navigation_task),
                        force=True,
                    )
                scheduled_landings[contestant.pk] = team_def.start_time + datetime.timedelta(minutes=team_def.flight_time)

        # Delete any remaining mutable contestants that were not reused (i.e. team was deselected or schedule reduced)
        for unused_contestant in mutable_contestants:
            unused_contestant.delete()

        # Re-assign contestant numbers based on takeoff time for ALL contestants in task
        # Constraints:
        # 1. Locked contestants MUST keep their number.
        # 2. Unlocked contestants should be numbered to be "consistent with starting order as far as possible".

        all_contestants = list(navigation_task.contestant_set.all().order_by("takeoff_time"))

        def _keeps_its_number(c) -> bool:
            # A flight this run created or re-timed always gets a real number (it holds a temporary one now), however
            # its times compare with "Reschedule From".
            if c.pk in scheduled_landings:
                return False
            # Must match the freeze-set query above (locked_contestants / mutable_contestants):
            # a contestant whose calculator has started is frozen there too, but this loop
            # only checked schedule_locked - nothing sets schedule_locked when a calculator
            # starts (only the CIMA declaration lock and a manual UI toggle do), so a live
            # contestant could get renumbered here and collide with a new contestant's
            # number, raising IntegrityError on the (navigation_task, contestant_number)
            # unique constraint.
            calculator_started = hasattr(c, "contestanttrack") and c.contestanttrack.calculator_started
            return c.pk in locked_before_run or c.finished_by_time < first_takeoff_time or calculator_started

        # Identify locked numbers
        locked_numbers = set()
        historical_contestant_numbers = []
        for c in all_contestants:
            if _keeps_its_number(c):
                locked_numbers.add(c.contestant_number)
                if c.finished_by_time < first_takeoff_time:
                    historical_contestant_numbers.append(c.contestant_number)

        # Assign numbers
        target_number = max(historical_contestant_numbers) + 1 if historical_contestant_numbers else 1
        for c in all_contestants:
            if _keeps_its_number(c):
                # Locked: Update target to be at least this + 1, so subsequent unlocked are higher if possible
                if c.contestant_number >= target_number:
                    target_number = c.contestant_number + 1
            else:
                # Unlocked: Assign next available number
                while target_number in locked_numbers:
                    target_number += 1

                c.contestant_number = target_number
                c.save(update_fields=["contestant_number"])
                target_number += 1

        _remember_schedule_start(navigation_task, first_takeoff_time)

    # Everything has its final time and number now: look for clashes with other tasks and for flights that end after
    # the task does.
    scheduled = list(navigation_task.contestant_set.filter(pk__in=scheduled_landings))
    warnings = _overlap_warnings(navigation_task, scheduled)
    warnings.extend(
        _finish_time_warnings(navigation_task, scheduled, _planned_landings(scheduled, scheduled_landings))
    )
    return ScheduleResult(True, [], list(solver.notes), warnings)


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
    late = []
    for contestant in sorted(contestants, key=lambda c: c.takeoff_time):
        minutes_late = (landings[contestant.pk] - navigation_task.finish_time).total_seconds() / 60
        if minutes_late > 0:
            late.append((contestant, landings[contestant.pk], math.ceil(minutes_late)))
    if not late:
        return []
    time_zone = navigation_task.contest.time_zone
    warnings = [
        f"{len(late)} flight{'s are' if len(late) != 1 else ' is'} scheduled to land after the task's finish time "
        f"({_format_local(navigation_task, navigation_task.finish_time)} {time_zone}). The schedule is not limited by "
        "it; change the task's finish time, or use shorter intervals or fewer teams."
    ]
    for contestant, landing, minutes_late in late[:maximum_listed]:
        hours, minutes = divmod(minutes_late, 60)
        by = f"{hours} h {minutes} min" if hours else f"{minutes} min"
        warnings.append(f"{_flight_label(contestant)} lands at {_format_local(navigation_task, landing)}, {by} late.")
    if len(late) > maximum_listed:
        warnings.append(f"... and {len(late) - maximum_listed} more flights.")
    return warnings
