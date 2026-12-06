import datetime
import logging
import os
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
            with nothing changed is fast. Ignored for frozen teams.
        """
        self.pk = pk
        self.flight_time = int(np.ceil(flight_time))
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

    def get_tracker_id(self):
        return f"{self.tracker_id.replace(':', '_')}_{self.tracker_service}"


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
        # Reasons the schedule was refused (only set when no schedule was found).
        self.optimisation_messages = []
        # Neutral remarks about a schedule that was found (not warnings).
        self.notes = []

        self.optimal_solution = False
        self.objective_value = self.objective_bound = None

    def time_to_slot(self, takeoff_time: datetime.datetime) -> int:
        return int(((takeoff_time - self.first_takeoff_time).total_seconds() / 60) / self.minutes_per_slot)

    def schedule_teams(self) -> List[TeamDefinition]:
        """

        :return: Dictionary where the keys are team pk and the values are takeoff times
        """
        model = cp_model.CpModel()
        start_vars = self.__create_start_variables(model)

        finish_exprs = [start_vars[team.pk] + team.flight_time for team in self.teams]
        latest_finish = model.NewIntVar(
            min(team.flight_time for team in self.teams), self.contest_duration, "latest_finish"
        )
        model.AddMaxEquality(latest_finish, finish_exprs)
        model.Minimize(latest_finish)

        self.__add_resource_no_overlap_constraints(model, start_vars)
        self.__add_precedence_constraints(model, start_vars)
        self.__add_hints(model, start_vars)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.max_solve_seconds
        solver.parameters.relative_gap_limit = self.RELATIVE_GAP_LIMIT
        # CP-SAT defaults to single-threaded search; proving optimality (not just finding a
        # feasible schedule) on this problem shape benefits substantially from parallel search
        # portfolios sharing learned clauses.
        solver.parameters.num_search_workers = min(8, os.cpu_count() or 1)
        logger.debug("Running CP-SAT solve")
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
            return self.__generate_takeoff_times_from_solution(solver, start_vars)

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
                both = f"{a.label} and {b.label} are both locked"
                gap = sb - sa
                if gap < self.minimum_start_interval:
                    messages.append(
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
                        messages.append(
                            f"{both} and {how}; the finish interval is {minutes(self.minimum_finish_interval)}."
                        )
                shared = []
                if a.aircraft_registration == b.aircraft_registration:
                    shared.append((f"the aircraft {a.aircraft_registration}", self.aircraft_switch_time, "aircraft"))
                if a.get_tracker_id() == b.get_tracker_id():
                    shared.append((f"the tracker {a.tracker_id}", tracker_switch, "tracker"))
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
                    messages.append(f"{both} and share {what}, but {timing}; the {rule} switch time is {minutes(switch)}.")
        return messages

    def __add_hints(self, model: cp_model.CpModel, start_vars: Dict[int, cp_model.IntVar]):
        """Start the search from the current schedule: when nothing changed it is already a solution."""
        max_start = self.contest_duration - min(team.flight_time for team in self.teams)
        for team in self.teams:
            if team.frozen or team.hint_start_time is None:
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

    def __generate_takeoff_times_from_solution(
        self, solver: cp_model.CpSolver, start_vars: Dict[int, cp_model.IntVar]
    ) -> List[TeamDefinition]:
        for team in self.teams:
            slot = solver.Value(start_vars[team.pk])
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
            tracker_groups.setdefault(team.get_tracker_id(), []).append(team)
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

    def __add_precedence_constraints(self, model: cp_model.CpModel, start_vars: Dict[int, cp_model.IntVar]):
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
        for i in range(len(self.teams)):
            team = self.teams[i]
            for j in range(i + 1, len(self.teams)):
                other_team = self.teams[j]
                team_first = model.NewBoolVar(f"before_{team.pk}_{other_team.pk}")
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
