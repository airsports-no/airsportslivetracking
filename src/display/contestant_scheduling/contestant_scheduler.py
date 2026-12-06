import datetime
import logging
import math
import os
import time
from typing import Dict, List, Optional

import numpy as np
from django.conf import settings
from ortools.sat.python import cp_model

logger = logging.getLogger(__name__)


class TeamDefinition:
    def __init__(
        self,
        pk: int,
        flight_time: float,
        tracker_id: str,
        tracker_service: str,
        aircraft_registration: str,
        member1: Optional[int],
        member2: Optional[int],
        frozen: bool,
        start_time: Optional[datetime.datetime],
        label: Optional[str] = None,
        hint_start_time: Optional[datetime.datetime] = None,
        air_speed: Optional[float] = None,
        resource_only: bool = False,
        tracker_ids: Optional[List[str]] = None,
    ):
        """

        :param pk:
        :param airspeed:
        :param flight_time: decimal_minutes
        :param tracker_id:
        :param tracker_service:
        :param member1: Key of crewmember or None
        :param member2: Key of crewmember or None
        :param aircraft_registration:
        :param label: How the team is named to the user in messages (for example "Stella Stall (#3)").
        :param hint_start_time: The take-off time the team has now; the solver starts its search from it, so a re-run
            with nothing changed is fast, and the second phase keeps the flight as close to it as it can. Ignored for
            frozen teams.
        :param air_speed: Used to order flights that have no current time: the slower take off first.
        :param tracker_ids: Every tracker the flight uses (a crew that is tracked on both phones uses two). tracker_id is
            the first; without this the flight has just that one.
        :param resource_only: A flight the run does not move that only keeps its aircraft, crew and tracker busy (for
            example one that landed shortly before the first possible take-off). It is not part of the overtaking
            rules and not of the length of the schedule.
        """
        self.pk = pk
        self.raw_flight_time = float(flight_time)
        self.flight_time = int(np.ceil(flight_time))
        self.tracker_ids = [tracker_id] if tracker_ids is None else list(tracker_ids)
        self.tracker_id = tracker_id
        self.tracker_service = tracker_service
        self.aircraft_registration = aircraft_registration
        self.member1 = member1
        self.member2 = member2
        self.start_time = start_time
        self.start_slot = None
        self.frozen = frozen
        self.label = label or f"team {pk}"
        self.hint_start_time = hint_start_time
        self.air_speed = air_speed
        self.resource_only = resource_only

    def get_tracker_id(self):
        return f"{self.tracker_id.replace(':', '_')}_{self.tracker_service}"

    def tracker_keys(self) -> set:
        """One key per tracker the flight uses. The first one is always there (a flight without a tracker id shares "no
        tracker" with the others, as before); the other ids count only when they are set."""
        keys = {self.get_tracker_id()}
        keys.update(f"{tid.replace(':', '_')}_{self.tracker_service}" for tid in self.tracker_ids if tid)
        return keys

    def shared_tracker(self, other: "TeamDefinition") -> Optional[str]:
        """The id of a tracker both flights use, or None."""
        shared = self.tracker_keys() & other.tracker_keys()
        if not shared:
            return None
        for tid in [self.tracker_id, *self.tracker_ids]:
            if f"{tid.replace(':', '_')}_{self.tracker_service}" in shared:
                return tid
        return self.tracker_id


class Solver:
    """
    Schedules contestant takeoff times for a navigation task: minimise the makespan (first
    takeoff -> last landing) subject to two kinds of hard constraint -

    - Resource exclusivity: two contestants sharing an aircraft, tracker, or crew member cannot
      fly simultaneously, and need a resource-specific switch-time buffer between one landing
      and the next one taking off (aircraft_switch_time / tracker_switch_time / crew_switch_time).
    - No overtaking: for every pair of contestants (regardless of shared resources), whichever
      one starts first must also finish first - by at least minimum_finish_interval - and starts
      must be at least minimum_start_interval apart. Aircraft flying the same route must never
      cross the finish line out of the order they crossed the start line in.

    Modelled as a CP-SAT constraint-satisfaction problem (see __add_resource_no_overlap_constraints
    and __add_precedence_constraints). Previously a big-M MILP solved with PuLP/CBC, with a
    hand-rolled greedy heuristic used as the actual production schedule whenever optimise=False;
    CP-SAT solves this problem shape (interval scheduling, disjunctive resource constraints,
    precedence) fast enough that the greedy shortcut is no longer needed - this always solves
    for a real optimum (or best-found-within-budget) schedule.

    The search horizon is fixed at HORIZON_MINUTES after the first take-off time; the task's own finish time does
    not limit it (the caller warns about flights that end up after it).
    """

    HORIZON_MINUTES = 1440 * 2  # Two days
    # Overridden by settings.SCHEDULER_MAX_SOLVE_SECONDS. The request that runs the solver must also build the model
    # and save the flights, and production's load balancer gives up after 60 s.
    DEFAULT_MAX_SOLVE_SECONDS = 20
    # Stop as soon as the schedule is proven to be at most this fraction longer than the best possible one. Measured
    # on 30-100 teams: the schedule length at 5-20 s is within 1 % of what 60 s finds.
    RELATIVE_GAP_LIMIT = 0.01
    # Share of the time budget the first phase (shortest schedule) may use; the second phase (least change) gets what
    # is left, so a first phase that ends early gives its time to the second.
    PHASE_ONE_SHARE = 0.6
    # Fixed so that the same input gives the same schedule.
    RANDOM_SEED = 1
    # The current schedule is kept (as the length phase 2 holds) when the search finds one that is shorter by less than
    # this: the larger of KEEP_CURRENT_MINUTES and KEEP_CURRENT_SHARE of the current length.
    KEEP_CURRENT_MINUTES = 5
    KEEP_CURRENT_SHARE = 0.02
    # CP-SAT's deterministic time is not seconds; this converts the time budget into the limit of deterministic work
    # (measured on this problem: about one unit per wall-clock second per worker).
    DETERMINISTIC_TIME_PER_SECOND = 1.0

    def __init__(
        self,
        first_takeoff_time: datetime.datetime,
        teams: List[TeamDefinition],
        minimum_start_interval: int = 5,
        minimum_finish_interval: int = 5,
        aircraft_switch_time: int = 20,
        tracker_switch_time: int = 5,
        tracker_start_lead_time: int = 0,
        crew_switch_time: int = 20,
    ):
        self.first_takeoff_time = first_takeoff_time
        self.teams = teams
        self.team_map = {team.pk: team for team in teams}
        self.minutes_per_slot = 1
        self.contest_duration = self.HORIZON_MINUTES
        self.max_solve_seconds = float(getattr(settings, "SCHEDULER_MAX_SOLVE_SECONDS", self.DEFAULT_MAX_SOLVE_SECONDS))
        self.minimum_start_interval = int(np.ceil(minimum_start_interval / self.minutes_per_slot))
        self.minimum_finish_interval = int(np.ceil(minimum_finish_interval / self.minutes_per_slot))
        self.aircraft_switch_time = int(np.ceil(aircraft_switch_time / self.minutes_per_slot))
        self.tracker_switch_time = int(np.ceil(tracker_switch_time / self.minutes_per_slot))
        self.crew_switch_time = int(np.ceil(crew_switch_time / self.minutes_per_slot))
        self.tracker_start_lead_time = int(np.ceil(tracker_start_lead_time / self.minutes_per_slot))
        self._cover_seconds_of_frozen_starts()
        # Reasons the schedule was refused (only set when no schedule was found).
        self.optimisation_messages = []
        # Neutral remarks about a schedule that was found (not warnings).
        self.notes = []

        self.optimal_solution = False
        self.objective_value = self.objective_bound = None

    def _cover_seconds_of_frozen_starts(self) -> None:
        """
        A locked flight at 10:00:30 sits in slot 10:00 (the slot is a whole minute). Its real landing is then later than the
        slot's end, so the flight is made as long as it takes to reach its real landing: another flight cannot be placed
        in the half minute it is still using the aircraft, crew or tracker.
        """
        for team in self.teams:
            if team.frozen and team.start_time is not None:
                seconds_into_slot = (team.start_time - self.first_takeoff_time).total_seconds() % 60
                team.flight_time = int(np.ceil(team.raw_flight_time + seconds_into_slot / 60))

    def time_to_slot(self, takeoff_time: datetime.datetime) -> int:
        return math.floor(((takeoff_time - self.first_takeoff_time).total_seconds() / 60) / self.minutes_per_slot)

    @property
    def scheduled_teams(self) -> List[TeamDefinition]:
        """The teams the run schedules or that count for the overtaking rules (all but the resource-only flights)."""
        return [team for team in self.teams if not team.resource_only]

    def _build_model(self):
        """The constraints (resources, overtaking); the objectives are added by the phases."""
        model = cp_model.CpModel()
        start_vars = self.__create_start_variables(model)
        scheduled = self.scheduled_teams
        latest_finish = model.NewIntVar(
            min(team.flight_time for team in scheduled), self.contest_duration, "latest_finish"
        )
        model.AddMaxEquality(latest_finish, [start_vars[team.pk] + team.flight_time for team in scheduled])
        self.__add_resource_no_overlap_constraints(model, start_vars)
        before = self.__add_precedence_constraints(model, start_vars)
        return model, start_vars, latest_finish, before

    def _parameters(self, seconds: float, workers: int) -> cp_model.CpSolver:
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = max(seconds, 0.1)
        solver.parameters.random_seed = self.RANDOM_SEED
        solver.parameters.num_search_workers = workers
        if workers == 1:
            # One worker with a fixed seed and a limit in deterministic work, not wall-clock time: for a given target
            # length the second phase gives the same schedule every time. (The parallel first phase is not reproducible,
            # which is why the target length is only taken from it when it is clearly better than the current schedule.)
            solver.parameters.max_deterministic_time = max(seconds, 0.1) * self.DETERMINISTIC_TIME_PER_SECOND
        return solver

    def _current_length(self) -> Optional[int]:
        """
        The last landing of the schedule the flights have now, when every flight the run schedules has a current time and
        that schedule satisfies every rule (the locked flights and the flights before the first take-off included);
        otherwise None.
        """
        movable = [t for t in self.scheduled_teams if not t.frozen]
        if not movable or any(t.hint_start_time is None for t in movable):
            return None
        model, start_vars, latest_finish, _before = self._build_model()
        for team in movable:
            slot = self.time_to_slot(team.hint_start_time)
            if not 0 <= slot <= self.contest_duration - team.flight_time:
                return None
            model.Add(start_vars[team.pk] == slot)
        solver = self._parameters(min(5.0, max(self.max_solve_seconds * 0.1, 0.5)), 1)
        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None
        return int(solver.Value(latest_finish))

    def _target_length(self, found: int) -> tuple[int, Optional[Dict[int, int]]]:
        """
        The length phase 2 keeps. The search of phase 1 is not reproducible and may find a schedule a few minutes shorter
        than the current one by shuffling everything: when the current schedule satisfies every rule and phase 1 improves on
        its length by less than max(5 minutes, 2 %), the current length is the target (and the current times the starting
        point of phase 2), so a re-run with nothing changed changes nothing. Returns (target, current slots or None).
        """
        current = self._current_length()
        if current is None:
            return found, None
        if current - found < max(self.KEEP_CURRENT_MINUTES, self.KEEP_CURRENT_SHARE * current):
            slots = {
                team.pk: self.time_to_slot(team.hint_start_time) if not team.frozen else self.time_to_slot(team.start_time)
                for team in self.scheduled_teams
            }
            return current, slots
        return found, None

    def schedule_teams(self) -> List[TeamDefinition]:
        """
        Two phases, so that a re-run does not reshuffle everybody:

        1. minimise the last landing (the length of the schedule);
        2. keep that length, and minimise the change from the current schedule (the sum over the flights that have a
           take-off time now of how far they move); the flights without one are put slowest first (lower air speed
           takes off earlier, ties by the order they were given in), which is a secondary objective: it never makes
           the schedule longer or moves another flight.

        The same input gives the same schedule (fixed seed, deterministic search limits).

        :return: the teams with their start times; empty when no schedule was found (see optimisation_messages)
        """
        if not self.scheduled_teams:
            return self.teams
        started = time.monotonic()
        model, start_vars, latest_finish, before = self._build_model()
        model.Minimize(latest_finish)
        self.__add_hints(model, start_vars)

        phase_one_seconds = self.max_solve_seconds * self.PHASE_ONE_SHARE
        solver = self._parameters(phase_one_seconds, min(8, os.cpu_count() or 1))
        solver.parameters.max_deterministic_time = 1e18
        solver.parameters.relative_gap_limit = self.RELATIVE_GAP_LIMIT
        logger.debug("Running CP-SAT solve, phase 1")
        status = solver.Solve(model)

        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            self.objective_value, self.objective_bound = solver.ObjectiveValue(), solver.BestObjectiveBound()
        self.optimal_solution = self.is_proven_optimal(status, self.objective_value, self.objective_bound)
        status_name = solver.StatusName(status)
        logger.debug(f"CP-SAT solve status: {status_name}")

        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if not self.optimal_solution:
                logger.info(
                    f"Schedule found but not proven optimal (status: {status_name}, "
                    f"{solver.WallTime():.1f}s of {self.max_solve_seconds:g}s, length {self.objective_value:g} min, "
                    f"lower bound {self.objective_bound:g} min)"
                )
                self.notes.append("The schedule satisfies every rule, but it was not proven to be the shortest possible.")
            slots = {team.pk: solver.Value(start_vars[team.pk]) for team in self.teams}
            found = int(round(self.objective_value))
            target, current_slots = self._target_length(found)
            remaining = self.max_solve_seconds - (time.monotonic() - started)
            slots = self.__minimise_change({**slots, **(current_slots or {})}, target, remaining)
            return self.__generate_takeoff_times_from_solution(slots)

        if status == cp_model.INFEASIBLE:
            conflicts = self.describe_locked_conflicts()
            if conflicts:
                self.optimisation_messages.append(
                    "No schedule is possible because the locked flights cannot all hold. "
                    "Unlock one of each clashing pair, or change the intervals or switch times."
                )
                self.optimisation_messages.extend(conflicts)
            else:
                self.optimisation_messages.append(
                    "No schedule is possible with these settings, although no two locked flights clash directly. "
                    "Try shorter intervals or switch times, or unlock some flights."
                )
        elif status == cp_model.UNKNOWN:
            # Out of time, not proven impossible: this says nothing about the locked flights.
            self.optimisation_messages.append(
                f"No schedule was found in the {self.max_solve_seconds:g} seconds allowed. Try again, select fewer "
                "teams, or use shorter intervals and switch times."
            )
        else:
            self.optimisation_messages.append(
                f"The scheduler could not build a schedule (solver status: {status_name})."
            )
        return []

    def __minimise_change(self, slots: Dict[int, int], length: int, seconds: float) -> Dict[int, int]:
        """
        Phase 2: with the last landing no later than [length], move the flights as little as possible from the
        schedule they have now, and order the flights that have none slowest first. [slots] (phase 1's schedule) is the
        fallback and the starting point; it is returned when nothing better is found in [seconds].
        """
        movable = [t for t in self.scheduled_teams if not t.frozen]
        if not movable or seconds < 0.5:
            return slots
        model, start_vars, latest_finish, before = self._build_model()
        model.Add(latest_finish <= length)

        horizon = self.contest_duration
        moved = []
        for team in movable:
            if team.hint_start_time is None:
                continue
            current = self.time_to_slot(team.hint_start_time)
            distance = model.NewIntVar(0, 2 * horizon + abs(current), f"moved_{team.pk}")
            model.AddAbsEquality(distance, start_vars[team.pk] - current)
            moved.append(distance)

        # Flights without a current time: the preferred order is slowest first, ties by the order given.
        fresh = [t for t in movable if t.hint_start_time is None]
        preferred = {
            team.pk: rank
            for rank, team in enumerate(
                sorted(
                    fresh,
                    key=lambda t: (
                        t.air_speed if t.air_speed is not None else -t.flight_time,
                        -t.flight_time,
                        t.pk,
                    ),
                )
            )
        }
        inversions = []
        for (first_pk, second_pk), first_is_earlier in before.items():
            if first_pk in preferred and second_pk in preferred:
                # first_is_earlier: the first of the pair takes off before the second
                inversions.append(first_is_earlier.Not() if preferred[first_pk] < preferred[second_pk] else first_is_earlier)
        weight = len(inversions) + 1
        model.Minimize(weight * sum(moved) + sum(inversions))

        for team in self.teams:
            if not team.frozen:
                model.AddHint(start_vars[team.pk], slots[team.pk])

        solver = self._parameters(seconds, 1)
        logger.debug("Running CP-SAT solve, phase 2")
        status = solver.Solve(model)
        logger.debug(f"CP-SAT phase 2 status: {solver.StatusName(status)}")
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {team.pk: solver.Value(start_vars[team.pk]) for team in self.teams}
        return slots

    @staticmethod
    def is_proven_optimal(status: int, objective: Optional[float], bound: Optional[float]) -> bool:
        """
        CP-SAT reports OPTIMAL also when it stops inside RELATIVE_GAP_LIMIT, so a schedule up to that fraction longer
        than the shortest possible one would look proven. Only an objective equal to the proven bound is.
        """
        if status != cp_model.OPTIMAL or objective is None or bound is None:
            return False
        return abs(objective - bound) < 1e-6

    def describe_locked_conflicts(self) -> List[str]:
        """
        Pair-test the frozen (locked) teams against the rules the model enforces and describe every violated pair.
        Empty when no two locked flights clash directly.
        """
        return [text for _a, _b, text in self.frozen_conflicts("{a} and {b} are both locked")]

    def frozen_conflicts(self, both_template: str) -> List[tuple]:
        """
        The violated pairs among the frozen teams as (pk of the first, pk of the second, text); both_template says who the
        pair is ("{a}" and "{b}" are their labels). The page uses it to check a flight that was moved by hand against the
        same rules the scheduler keeps.
        """
        frozen = sorted(
            (t for t in self.teams if t.frozen and t.start_time is not None),
            key=lambda t: self.time_to_slot(t.start_time),
        )
        tracker_switch = max(self.tracker_switch_time, self.tracker_start_lead_time)

        def minutes(n: int) -> str:
            return f"{n} minute" if abs(n) == 1 else f"{n} minutes"

        def crew(team: TeamDefinition) -> set:
            return {m for m in (team.member1, team.member2) if m is not None}

        messages = []
        for i, a in enumerate(frozen):
            for b in frozen[i + 1 :]:
                sa, sb = self.time_to_slot(a.start_time), self.time_to_slot(b.start_time)
                both = both_template.format(a=a.label, b=b.label)
                pair = []
                gap = sb - sa
                if a.resource_only or b.resource_only:
                    pass  # only the resources count for these, not the overtaking rules
                elif gap < self.minimum_start_interval:
                    pair.append(
                        f"{both} and take off {minutes(gap)} apart; the start interval is "
                        f"{minutes(self.minimum_start_interval)}."
                    )
                else:
                    finish_gap = (sb + b.flight_time) - (sa + a.flight_time)
                    if finish_gap < self.minimum_finish_interval:
                        how = (
                            f"land {minutes(finish_gap)} apart"
                            if finish_gap >= 0
                            else f"would land in the opposite order of their take-offs ({minutes(-finish_gap)} apart)"
                        )
                        pair.append(
                            f"{both} and {how}; the finish interval is {minutes(self.minimum_finish_interval)}."
                        )
                shared = []
                if a.aircraft_registration == b.aircraft_registration:
                    shared.append((f"the aircraft {a.aircraft_registration}", self.aircraft_switch_time, "aircraft"))
                if (shared_tracker := a.shared_tracker(b)) is not None:
                    shared.append((f"the tracker {shared_tracker}", tracker_switch, "tracker"))
                if crew(a) & crew(b):
                    shared.append(("a crew member", self.crew_switch_time, "crew"))
                for what, switch, rule in shared:
                    between = sb - (sa + a.flight_time)
                    if between >= switch:
                        continue
                    if between < 0:
                        timing = "their flights overlap in time"
                    else:
                        timing = f"{b.label} takes off {minutes(between)} after {a.label} lands"
                    pair.append(f"{both} and share {what}, but {timing}; the {rule} switch time is {minutes(switch)}.")
                messages.extend((a.pk, b.pk, text) for text in pair)
        return messages

    def __add_hints(self, model: cp_model.CpModel, start_vars: Dict[int, cp_model.IntVar]):
        """Start the search from the current schedule: when nothing changed it is already a solution."""
        max_start = self.contest_duration - min(team.flight_time for team in self.teams)
        for team in self.teams:
            if team.frozen or team.resource_only or team.hint_start_time is None:
                continue
            slot = self.time_to_slot(team.hint_start_time)
            if 0 <= slot <= max_start:
                model.AddHint(start_vars[team.pk], slot)

    def __create_start_variables(self, model: cp_model.CpModel) -> Dict[int, cp_model.IntVar]:
        max_duration = self.contest_duration - min(team.flight_time for team in self.teams)
        start_vars = {}
        for team in self.teams:
            if team.frozen:
                if team.start_time is None:
                    # Should not happen for frozen teams, but fallback
                    lower_bound, upper_bound = 0, max_duration
                else:
                    slot = self.time_to_slot(team.start_time)
                    lower_bound = upper_bound = slot
            else:
                lower_bound, upper_bound = 0, max_duration
            start_vars[team.pk] = model.NewIntVar(lower_bound, upper_bound, f"start_{team.pk}")
        return start_vars

    def __generate_takeoff_times_from_solution(self, slots: Dict[int, int]) -> List[TeamDefinition]:
        for team in self.teams:
            slot = slots[team.pk]
            self.team_map[team.pk].start_time = self.first_takeoff_time + datetime.timedelta(
                minutes=slot * self.minutes_per_slot
            )
            self.team_map[team.pk].start_slot = slot
        self.dump_solution()
        return self.teams

    def dump_solution(self):
        teams = sorted(self.teams, key=lambda t: t.start_slot if t.start_slot is not None else -1)
        for team in teams:
            logger.debug(f"Team {team} will start in slot {team.start_slot} at {team.start_time}")

    def __resource_groups(self):
        aircraft_groups, tracker_groups, crew_groups = {}, {}, {}
        for team in self.teams:
            aircraft_groups.setdefault(team.aircraft_registration, []).append(team)
            for key in team.tracker_keys():
                tracker_groups.setdefault(key, []).append(team)
            if team.member1 is not None:
                crew_groups.setdefault(team.member1, []).append(team)
            if team.member2 is not None:
                crew_groups.setdefault(team.member2, []).append(team)
        return aircraft_groups, tracker_groups, crew_groups

    def __add_resource_no_overlap_constraints(
        self, model: cp_model.CpModel, start_vars: Dict[int, cp_model.IntVar]
    ):
        """
        Two contestants sharing an aircraft/tracker/crew member cannot fly simultaneously, and
        need that resource's switch-time buffer between one landing and the next taking off.
        One NewFixedSizeIntervalVar per team per resource it participates in (sized
        flight_time + switch_time so the buffer is baked into the interval itself), then a
        single native AddNoOverlap per resource group - replaces the old ~150 lines of
        hand-rolled big-M pairwise constraints (display/contestant_scheduling/contestant_scheduler.py
        pre-rewrite, __nonoverlapping_aircraft/_trackers/_team_members) with no big-M numerical
        fragility and no risk of the two directions of a pair being independently non-binding.
        """
        aircraft_groups, tracker_groups, crew_groups = self.__resource_groups()
        # Tracker switch uses the more conservative (larger) of the two buffers the old code used
        # inconsistently depending on direction - see the migration plan for why.
        tracker_switch = max(self.tracker_switch_time, self.tracker_start_lead_time)

        for groups, switch_time, label in (
            (aircraft_groups, self.aircraft_switch_time, "aircraft"),
            (tracker_groups, tracker_switch, "tracker"),
            (crew_groups, self.crew_switch_time, "crew"),
        ):
            for key, teams in groups.items():
                if len(teams) <= 1:
                    continue
                intervals = [
                    model.NewFixedSizeIntervalVar(
                        start_vars[team.pk],
                        team.flight_time + switch_time,
                        f"{label}_{key}_{team.pk}",
                    )
                    for team in teams
                ]
                model.AddNoOverlap(intervals)

    def __add_precedence_constraints(
        self, model: cp_model.CpModel, start_vars: Dict[int, cp_model.IntVar]
    ) -> Dict[tuple, cp_model.IntVar]:
        """
        No-overtaking: for every pair of teams (independent of shared resources - all
        contestants in one navigation task fly the same route), whichever one starts first must
        also finish first, with the configured minimum_finish_interval buffer, and starts must
        be at least minimum_start_interval apart. One reified boolean per pair
        (OnlyEnforceIf/.Not() - a true either/or, unlike the old independent-binary-per-direction
        formulation this replaces) picks which team starts first; the required gap in each
        direction is max(minimum_start_interval, (starter's flight_time - other's flight_time) +
        minimum_finish_interval) - applied uniformly regardless of which team is faster, fixing
        the bug where the "roughly equal speed" case dropped this flight-time-difference
        correction term and could silently erode the configured finish-line buffer.
        """
        teams = self.scheduled_teams
        before = {}
        for i in range(len(teams)):
            team = teams[i]
            for j in range(i + 1, len(teams)):
                other_team = teams[j]
                team_first = model.NewBoolVar(f"before_{team.pk}_{other_team.pk}")
                before[(team.pk, other_team.pk)] = team_first
                gap_if_team_first = max(
                    self.minimum_start_interval,
                    (team.flight_time - other_team.flight_time) + self.minimum_finish_interval,
                )
                gap_if_other_first = max(
                    self.minimum_start_interval,
                    (other_team.flight_time - team.flight_time) + self.minimum_finish_interval,
                )
                model.Add(start_vars[other_team.pk] >= start_vars[team.pk] + gap_if_team_first).OnlyEnforceIf(
                    team_first
                )
                model.Add(start_vars[team.pk] >= start_vars[other_team.pk] + gap_if_other_first).OnlyEnforceIf(
                    team_first.Not()
                )
        return before
