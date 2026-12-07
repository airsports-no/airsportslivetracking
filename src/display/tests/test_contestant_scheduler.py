import datetime
import time
from unittest import TestCase
from unittest.mock import patch

from ortools.sat.python import cp_model

from display.contestant_scheduling.contestant_scheduler import TeamDefinition, Solver


class TestContestantScheduler(TestCase):
    def test_overlapping_aircraft(self):
        teams = [
            TeamDefinition(0, 5, "something1", "traccar", "aircraft_one", 1, 2, False, None),
            TeamDefinition(1, 5, "something2", "traccar", "aircraft_one", 3, 4, False, None),
        ]
        now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)  # the solver works on whole minutes
        solver = Solver(now, teams, minimum_start_interval=0, aircraft_switch_time=0)
        team_definitions = solver.schedule_teams()
        self.assertTrue(solver.optimal_solution)
        self.assertEqual(2, len(team_definitions))
        self.assertEqual(now, min([item.start_time for item in team_definitions]))
        self.assertEqual(
            5 * 60,
            abs((team_definitions[0].start_time - team_definitions[1].start_time).total_seconds()),
        )

    def test_overtaking(self):
        teams = [
            TeamDefinition(0, 2, "something", "traccar", "aircraft_one", 1, 2, False, None),
            TeamDefinition(1, 5, "something2", "traccar", "aircraft_two", 3, 4, False, None),
        ]
        now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)  # the solver works on whole minutes
        solver = Solver(now, teams, minimum_start_interval=2, minimum_finish_interval=5)
        team_definitions = solver.schedule_teams()
        self.assertTrue(solver.optimal_solution)
        self.assertEqual(now, min([item.start_time for item in team_definitions]))
        self.assertEqual(0, team_definitions[0].start_slot)
        self.assertEqual(2, team_definitions[1].start_slot)

    def test_minimum_finish_interval(self):
        teams = [
            TeamDefinition(0, 5, "something", "traccar", "aircraft_one", 1, 2, False, None),
            TeamDefinition(1, 6, "something2", "traccar", "aircraft_two", 3, 4, False, None),
        ]
        now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)  # the solver works on whole minutes
        solver = Solver(now, teams, minimum_start_interval=0, minimum_finish_interval=3)
        team_definitions = solver.schedule_teams()
        self.assertTrue(solver.optimal_solution)
        self.assertEqual(now, min([item.start_time for item in team_definitions]))
        self.assertEqual(0, team_definitions[0].start_slot)
        self.assertEqual(2, team_definitions[1].start_slot)

    def test_overlapping_tracker(self):
        teams = [
            TeamDefinition(0, 5, "something", "traccar", "aircraft_one", 1, 2, False, None),
            TeamDefinition(1, 5, "something", "traccar", "aircraft_two", 3, 4, False, None),
        ]
        now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)  # the solver works on whole minutes
        solver = Solver(
            now,
            teams,
            minimum_start_interval=0,
            minimum_finish_interval=0,
            tracker_switch_time=0,
            tracker_start_lead_time=1,
        )
        team_definitions = solver.schedule_teams()
        self.assertTrue(solver.optimal_solution)
        self.assertEqual(2, len(team_definitions))
        self.assertEqual(now, min([item.start_time for item in team_definitions]))
        self.assertEqual(
            6 * 60,
            abs((team_definitions[0].start_time - team_definitions[1].start_time).total_seconds()),
        )
        team_definitions = sorted(team_definitions, key=lambda k: k.start_slot)
        self.assertEqual(0, team_definitions[0].start_slot)
        self.assertEqual(6, team_definitions[1].start_slot)

    def test_overlapping_crew(self):
        teams = [
            TeamDefinition(0, 5, "something", "traccar", "aircraft_one", 1, 2, False, None),
            TeamDefinition(1, 5, "something", "traccar", "aircraft_two", 1, None, False, None),
        ]
        now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)  # the solver works on whole minutes
        solver = Solver(
            now,
            teams,
            minimum_start_interval=0,
            minimum_finish_interval=0,
            tracker_switch_time=0,
            tracker_start_lead_time=1,
            crew_switch_time=10,
            aircraft_switch_time=0,
        )
        team_definitions = solver.schedule_teams()
        self.assertTrue(solver.optimal_solution)
        self.assertEqual(2, len(team_definitions))
        self.assertEqual(now, min([item.start_time for item in team_definitions]))
        self.assertEqual(
            15 * 60,
            abs((team_definitions[0].start_time - team_definitions[1].start_time).total_seconds()),
        )
        team_definitions = sorted(team_definitions, key=lambda k: k.start_slot)
        self.assertEqual(0, team_definitions[0].start_slot)
        self.assertEqual(15, team_definitions[1].start_slot)  # Flight time of the first team plus crew switch time


class TestSolverMessagesAndTime(TestCase):
    def test_locked_flights_that_take_off_too_close_are_named(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        teams = [
            TeamDefinition(0, 30, "t1", "traccar", "ac1", 1, 2, True, now, label="Stella Stall (#3)"),
            TeamDefinition(
                1, 30, "t2", "traccar", "ac2", 3, 4, True, now + datetime.timedelta(minutes=2), label="Nils Navigator (#7)"
            ),
        ]
        solver = Solver(now, teams, minimum_start_interval=5)

        self.assertEqual([], solver.schedule_teams())

        self.assertIn(
            "Stella Stall (#3) and Nils Navigator (#7) are both locked and take off 2 minutes apart; "
            "the start interval is 5 minutes.",
            solver.optimisation_messages,
        )
        self.assertFalse(any("INFEASIBLE" in m for m in solver.optimisation_messages))

    def test_locked_flights_that_land_too_close_or_share_an_aircraft_are_named(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        teams = [
            TeamDefinition(0, 60, "t1", "traccar", "ac1", 1, 2, True, now, label="A (#1)"),
            TeamDefinition(1, 56, "t2", "traccar", "ac1", 3, 4, True, now + datetime.timedelta(minutes=5), label="B (#2)"),
        ]
        solver = Solver(now, teams, minimum_start_interval=5, minimum_finish_interval=2, aircraft_switch_time=20)

        solver.schedule_teams()

        joined = " ".join(solver.optimisation_messages)
        self.assertIn("A (#1) and B (#2) are both locked and land 1 minute apart; the finish interval is 2 minutes.", joined)
        self.assertIn("share the aircraft ac1, but their flights overlap in time; the aircraft switch time is 20 minutes.", joined)

    def test_running_out_of_time_does_not_blame_the_locked_flights(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        teams = [TeamDefinition(0, 30, "t1", "traccar", "ac1", 1, 2, False, None)]
        solver = Solver(now, teams)

        with patch("display.contestant_scheduling.contestant_scheduler.cp_model.CpSolver.Solve", return_value=cp_model.UNKNOWN):
            self.assertEqual([], solver.schedule_teams())

        (message,) = solver.optimisation_messages
        self.assertIn("No schedule was found in the", message)
        self.assertIn("seconds allowed", message)
        self.assertNotIn("locked", message)

    def test_slot_zero_sorts_first_in_the_log_dump(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        teams = [TeamDefinition(i, 10, f"t{i}", "traccar", f"ac{i}", i, None, False, None) for i in range(3)]
        solver = Solver(now, teams, minimum_start_interval=1, minimum_finish_interval=1)
        solver.schedule_teams()

        with self.assertLogs("display.contestant_scheduling.contestant_scheduler", level="DEBUG") as logs:
            solver.dump_solution()

        self.assertIn("slot 0", logs.output[0])

    def test_a_rerun_with_the_current_schedule_as_hint_gives_the_same_schedule(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)

        def teams(hints=None):
            return [
                TeamDefinition(
                    i, 40, f"t{i}", "traccar", f"ac{i}", i, None, False, None, hint_start_time=hints[i] if hints else None
                )
                for i in range(8)
            ]

        first = Solver(now, teams())
        first_result = first.schedule_teams()
        second = Solver(now, teams({t.pk: t.start_time for t in first_result}))
        second_result = second.schedule_teams()

        self.assertEqual(
            max(t.start_slot for t in first_result), max(t.start_slot for t in second_result)
        )

    def test_thirty_teams_are_scheduled_within_the_time_limit(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        # 30 teams on 10 aircraft with shared trackers and crews: the hard case from the review.
        teams = [
            TeamDefinition(
                i,
                60 + (i % 7),
                f"tracker{i % 12}",
                "traccar",
                f"aircraft{i % 10}",
                100 + i % 20,
                200 + i % 25 if i % 3 == 0 else None,
                False,
                None,
            )
            for i in range(30)
        ]
        solver = Solver(now, teams)

        started = time.monotonic()
        result = solver.schedule_teams()
        elapsed = time.monotonic() - started

        self.assertEqual(30, len(result))
        # Search limit plus a little slack for building the model and extracting the schedule.
        self.assertLess(elapsed, solver.max_solve_seconds + 5)
        starts = sorted(t.start_slot for t in result)
        self.assertTrue(all(b - a >= 5 for a, b in zip(starts, starts[1:])))


class TestProvenOptimal(TestCase):
    def test_a_stop_inside_the_gap_limit_is_not_reported_as_proven(self):
        # CP-SAT says OPTIMAL when the objective is within the relative gap limit of the bound.
        self.assertFalse(Solver.is_proven_optimal(cp_model.OPTIMAL, 1000.0, 995.0))

    def test_an_objective_equal_to_the_bound_is_proven(self):
        self.assertTrue(Solver.is_proven_optimal(cp_model.OPTIMAL, 266.0, 266.0))

    def test_a_feasible_but_unproven_schedule_is_not_proven(self):
        self.assertFalse(Solver.is_proven_optimal(cp_model.FEASIBLE, 266.0, 266.0))

    def test_a_small_instance_is_still_proven_and_has_no_note(self):
        now = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
        teams = [TeamDefinition(i, 10, f"t{i}", "traccar", f"ac{i}", i, None, False, None) for i in range(3)]
        solver = Solver(now, teams)

        solver.schedule_teams()

        self.assertTrue(solver.optimal_solution)
        self.assertEqual([], solver.notes)
