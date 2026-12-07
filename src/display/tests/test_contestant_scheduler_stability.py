import datetime
from unittest import TestCase

from display.contestant_scheduling.contestant_scheduler import Solver, TeamDefinition


class TestSchedulerStability(TestCase):
    """A re-run must not reshuffle everybody, and the same input must give the same schedule."""

    START = datetime.datetime(2026, 1, 1, 10, tzinfo=datetime.timezone.utc)

    @staticmethod
    def team(pk, flight_time=60, air_speed=80, current=None, **kwargs):
        return TeamDefinition(
            pk,
            flight_time,
            f"tracker{pk}",
            "traccar",
            f"aircraft{pk}",
            pk * 10,
            pk * 10 + 1,
            False,
            None,
            hint_start_time=current,
            air_speed=air_speed,
            **kwargs,
        )

    def solve(self, teams, **kwargs):
        solver = Solver(self.START, teams, minimum_start_interval=5, minimum_finish_interval=2, **kwargs)
        solved = solver.schedule_teams()
        self.assertTrue(solved)
        return {t.pk: t.start_time for t in solved}

    @staticmethod
    def mixed(count=12, **kwargs):
        return [TestSchedulerStability.team(pk, 50 + 7 * (pk % 4), 70 + 10 * (pk % 3), **kwargs) for pk in range(count)]

    def test_same_input_gives_the_same_schedule(self):
        self.assertEqual(self.solve(self.mixed()), self.solve(self.mixed()))

    def test_rerun_with_nothing_changed_changes_nothing(self):
        first = self.solve(self.mixed())
        teams = [self.team(pk, 50 + 7 * (pk % 4), 70 + 10 * (pk % 3), current=first[pk]) for pk in range(12)]
        self.assertEqual(first, self.solve(teams))

    def test_adding_one_team_moves_as_few_others_as_possible(self):
        # A tight schedule (5 minutes apart); one more team fits at the end, so nobody else has to move.
        existing = {pk: self.START + datetime.timedelta(minutes=5 * pk) for pk in range(10)}
        teams = [self.team(pk, current=existing[pk]) for pk in range(10)] + [self.team(10)]
        solved = self.solve(teams)
        for pk in range(10):
            self.assertEqual(existing[pk], solved[pk], f"team {pk} was moved")
        self.assertEqual(self.START + datetime.timedelta(minutes=50), solved[10])

    def test_the_length_of_the_schedule_comes_before_keeping_the_current_times(self):
        # The current schedule is 8 minutes apart; the shortest possible is 5 apart, and that is what a run makes.
        existing = {pk: self.START + datetime.timedelta(minutes=8 * pk) for pk in range(4)}
        solved = self.solve([self.team(pk, current=existing[pk]) for pk in range(4)])
        self.assertEqual(self.START + datetime.timedelta(minutes=15), max(solved.values()))

    def test_a_current_schedule_a_few_minutes_longer_than_the_shortest_is_kept(self):
        # 6 minutes apart: the last landing is 3 minutes later than the shortest possible (5 apart), less than the 5 minutes
        # (or 2 %) that justify moving everybody.
        existing = {pk: self.START + datetime.timedelta(minutes=6 * pk) for pk in range(4)}
        solved = self.solve([self.team(pk, current=existing[pk]) for pk in range(4)])
        self.assertEqual(existing, solved)

    def test_the_length_is_the_one_the_search_found_when_nothing_is_current(self):
        teams = self.mixed(14)
        solver = Solver(self.START, teams, minimum_start_interval=5, minimum_finish_interval=2)
        solved = solver.schedule_teams()
        last = max(t.start_slot + t.flight_time for t in solved)
        self.assertEqual(round(solver.objective_value), last)

    def fixed(self, pk, start, flight_time=60, aircraft="aircraft9", **kwargs):
        return TeamDefinition(
            pk, flight_time, f"tracker{pk}", "traccar", aircraft, pk * 10, pk * 10 + 1, True, start, **kwargs
        )

    def test_a_fixed_flight_holds_its_tracker_for_its_stored_window(self):
        # Takes off 11:00 but has held the tracker since 10:45 and holds it until 12:10: another flight on that tracker, with
        # another crew and aircraft, may not use it from 10:00 for 50 minutes (that would end at 10:50).
        fixed = self.fixed(-1, self.START + datetime.timedelta(minutes=60))
        fixed.tracker_id = "shared"
        fixed.tracker_window = (self.START + datetime.timedelta(minutes=45), self.START + datetime.timedelta(minutes=130))
        team = self.team(0, flight_time=50)
        team.tracker_id = "shared"
        Solver(
            self.START, [fixed, team], minimum_start_interval=5, minimum_finish_interval=2, tracker_switch_time=0
        ).schedule_teams()
        self.assertGreaterEqual(team.start_time, self.START + datetime.timedelta(minutes=130))

    def test_a_take_off_a_few_seconds_before_the_minute_is_not_reused_early(self):
        # 09:59:30 + 60 minutes lands 10:59:30; with 30 minutes of aircraft switch the aircraft is free at 11:29:30
        fixed = self.fixed(-1, self.START - datetime.timedelta(seconds=30), aircraft="aircraft0")
        team = self.team(0)
        Solver(
            self.START, [fixed, team], minimum_start_interval=5, minimum_finish_interval=2, aircraft_switch_time=30
        ).schedule_teams()
        self.assertGreaterEqual(team.start_time, self.START + datetime.timedelta(minutes=89, seconds=30))
        self.assertEqual(self.START + datetime.timedelta(minutes=90), team.start_time)

    def test_a_current_schedule_with_seconds_is_returned_on_whole_minutes(self):
        current = {
            0: self.START + datetime.timedelta(seconds=50),
            1: self.START + datetime.timedelta(minutes=5, seconds=50),
        }
        teams = [self.team(pk, current=current[pk]) for pk in (0, 1)]
        solved = self.solve(teams)
        for moment in solved.values():
            self.assertEqual((0, 0), (moment.second, moment.microsecond))
        self.assertGreaterEqual(abs((solved[1] - solved[0]).total_seconds()), 300)

    def test_seconds_are_not_kept_inside_the_computed_part_of_a_fixed_flights_tracker_window(self):
        # The fixed flight takes off at 12:00 (computed tracker window from 11:45), its stored window starts at 11:55. The
        # flight before it ends at 11:45:40 with the seconds it has now: inside the computed window, outside the stored one.
        fixed = self.fixed(-1, self.START + datetime.timedelta(minutes=120))
        fixed.tracker_id = "shared"
        fixed.tracker_window = (self.START + datetime.timedelta(minutes=115), self.START + datetime.timedelta(minutes=190))
        current = self.START + datetime.timedelta(minutes=5, seconds=40)
        team = self.team(0, flight_time=100, current=current)
        team.tracker_id = "shared"
        solver = Solver(
            self.START,
            [fixed, team],
            minimum_start_interval=5,
            minimum_finish_interval=2,
            tracker_switch_time=15,
            tracker_start_lead_time=15,
        )
        solver.schedule_teams()
        self.assertLessEqual(team.start_time + datetime.timedelta(minutes=100), self.START + datetime.timedelta(minutes=105))

    def test_seconds_that_break_a_rule_are_not_kept(self):
        # 4 minutes 30 seconds apart: the same minutes as 0 and 5 apart would be allowed, the real times are not
        current = {0: self.START, 1: self.START + datetime.timedelta(minutes=4, seconds=30)}
        solved = self.solve([self.team(pk, current=current[pk]) for pk in (0, 1)])
        self.assertGreaterEqual(abs((solved[1] - solved[0]).total_seconds()), 300)

    def test_a_first_run_is_slowest_first_when_that_costs_nothing(self):
        # Equal flight times, so every order gives the same length; the slower aircraft take off first.
        teams = [
            self.team(0, air_speed=120),
            self.team(1, air_speed=60),
            self.team(2, air_speed=90),
            self.team(3, air_speed=60),
        ]
        solved = self.solve(teams)
        order = [pk for pk, _ in sorted(solved.items(), key=lambda item: item[1])]
        self.assertEqual([1, 3, 2, 0], order)  # the tie between 1 and 3 is broken by the number

    def test_slowest_first_never_makes_the_schedule_longer(self):
        # The slow aircraft takes off first (overtaking is not allowed); the fast one lands 2 minutes after it.
        teams = [self.team(0, flight_time=30, air_speed=120), self.team(1, flight_time=100, air_speed=60)]
        solver = Solver(self.START, teams, minimum_start_interval=5, minimum_finish_interval=2)
        solver.schedule_teams()
        end = max(t.start_time + datetime.timedelta(minutes=t.flight_time) for t in teams)
        self.assertEqual(self.START + datetime.timedelta(minutes=102), end)

    def test_a_resource_only_flight_before_the_first_take_off_still_blocks_its_aircraft(self):
        # Landed 09:55; with 30 minutes of aircraft switch the same aircraft cannot take off before 10:25.
        past = TeamDefinition(
            -1,
            55,
            "other",
            "traccar",
            "aircraft0",
            99,
            98,
            True,
            self.START - datetime.timedelta(minutes=60),
            resource_only=True,
        )
        team = self.team(0)
        self.solve([past, team], aircraft_switch_time=30)
        self.assertEqual(self.START + datetime.timedelta(minutes=25), team.start_time)

    def test_a_resource_only_flight_is_not_part_of_the_overtaking_rules(self):
        # It takes off 5 minutes before and lands long after the new flight would; only shared resources count.
        past = TeamDefinition(
            -1,
            300,
            "other",
            "traccar",
            "aircraft9",
            99,
            98,
            True,
            self.START - datetime.timedelta(minutes=5),
            resource_only=True,
        )
        team = self.team(0, flight_time=30)
        self.solve([past, team])
        self.assertEqual(self.START, team.start_time)
