"""
The seconds / minute-grid rules of the scheduler's solver (see the docstring of Solver), checked against an independent exact
checker that knows nothing of slots: every schedule the solver returns passes it, a current schedule on whole minutes is returned
untouched, and the flights the run does not move are compared with each other at their real times.
"""

import datetime
import random

from django.test import SimpleTestCase, override_settings

from display.contestant_scheduling.contestant_scheduler import Solver, TeamDefinition

START = datetime.datetime(2026, 1, 1, 10, tzinfo=datetime.timezone.utc)
SETTINGS = dict(
    minimum_start_interval=5,
    minimum_finish_interval=2,
    aircraft_switch_time=30,
    tracker_switch_time=10,
    crew_switch_time=15,
    tracker_start_lead_time=0,
    tracker_finish_margin=0,
)


def at(minutes=0, seconds=0):
    return START + datetime.timedelta(minutes=minutes, seconds=seconds)


def exact_violations(teams, starts, **settings):
    """
    Every rule on real timestamps, written without the solver: for each pair, the start interval and the finish order (flights
    that are not resource-only), and the switch time of every shared aircraft, crew member and tracker. Returns the clashes.
    """
    rules = {**SETTINGS, **settings}
    found = []
    for index, a in enumerate(teams):
        for b in teams[index + 1 :]:
            sa, sb = starts[a.pk], starts[b.pk]
            ea = sa + datetime.timedelta(minutes=a.flight_time)
            eb = sb + datetime.timedelta(minutes=b.flight_time)
            if not (a.resource_only or b.resource_only):
                need_a_first = max(
                    rules["minimum_start_interval"], a.flight_time - b.flight_time + rules["minimum_finish_interval"]
                )
                need_b_first = max(
                    rules["minimum_start_interval"], b.flight_time - a.flight_time + rules["minimum_finish_interval"]
                )
                if not (
                    sb - sa >= datetime.timedelta(minutes=need_a_first) or sa - sb >= datetime.timedelta(minutes=need_b_first)
                ):
                    found.append(("order", a.pk, b.pk))
            if a.get_tracker_id() == b.get_tracker_id():
                # The tracker is held from the lead before take-off (the lead time without the finish margin it includes)
                # until the margin after landing, and for the stored tracking window of a flight that has one
                def window(team, start, end):
                    opens = start - datetime.timedelta(minutes=rules["tracker_start_lead_time"] - rules["tracker_finish_margin"])
                    closes = end + datetime.timedelta(minutes=rules["tracker_finish_margin"])
                    if team.tracker_window is not None:
                        opens, closes = min(opens, team.tracker_window[0]), max(closes, team.tracker_window[1])
                    return opens, closes

                wa, wb = window(a, sa, ea), window(b, sb, eb)
                gap = datetime.timedelta(
                    minutes=max(rules["tracker_switch_time"], rules["tracker_start_lead_time"]) - rules["tracker_start_lead_time"]
                )
                if not (wb[0] >= wa[1] + gap or wa[0] >= wb[1] + gap):
                    found.append(("tracker", a.pk, b.pk))
            shared = []
            if a.aircraft_registration == b.aircraft_registration:
                shared.append(("aircraft", rules["aircraft_switch_time"]))
            if {a.member1, a.member2} & {b.member1, b.member2} - {None}:
                shared.append(("crew", rules["crew_switch_time"]))
            for name, switch in shared:
                gap = datetime.timedelta(minutes=switch)
                if not (sb >= ea + gap or sa >= eb + gap):
                    found.append((name, a.pk, b.pk))
    return found


def team(pk, flight_time=60, current=None, fixed_at=None, aircraft=None, tracker=None, crew=None, resource_only=False):
    return TeamDefinition(
        pk,
        flight_time,
        tracker or f"tracker{pk}",
        "traccar",
        aircraft or f"aircraft{pk}",
        crew if crew is not None else pk * 10,
        None,
        fixed_at is not None,
        fixed_at,
        hint_start_time=current,
        air_speed=80,
        resource_only=resource_only,
    )


def solve(teams, **overrides):
    solver = Solver(START, teams, **{**SETTINGS, **overrides})
    solved = solver.schedule_teams()
    return solver, {t.pk: t.start_time for t in solved}


@override_settings(SCHEDULER_MAX_SOLVE_SECONDS=4)
class TestFixedFlightsWithSeconds(SimpleTestCase):
    def test_a_new_flight_after_a_fixed_one_at_ten_past_fifty_seconds_starts_at_the_next_whole_minute(self):
        fixed = team(1, fixed_at=at(0, 50))
        movable = team(2, current=at(5))  # the current time is 4m10s after the fixed flight: against the 5 minute interval
        teams = [fixed, movable]
        _, starts = solve(teams)
        self.assertEqual(at(6), starts[2])
        self.assertEqual([], exact_violations(teams, starts))

    def test_after_a_fixed_flight_on_the_minute_five_minutes_is_enough(self):
        fixed = team(1, fixed_at=at(0))
        movable = team(2)
        _, starts = solve([fixed, movable])
        self.assertEqual(at(5), starts[2])

    def test_a_flight_before_a_fixed_one_is_placed_on_a_whole_minute_that_passes_exactly(self):
        fixed = team(1, fixed_at=at(20, 50))
        movable = team(2, current=at(15, 50))  # off the minute: only the target of the least change
        teams = [fixed, movable]
        _, starts = solve(teams)
        self.assertEqual([], exact_violations(teams, starts))
        self.assertEqual((0, 0), (starts[2].second, starts[2].microsecond))
        # 15:50 is nearest to 16:00, but a flight before one at 20:50 must start at 20:00 - 5 min at the latest (rounded outwards)
        self.assertEqual(at(15), starts[2])

    def test_a_flight_at_a_time_with_seconds_is_re_timed_to_a_whole_minute(self):
        fixed = team(1, 5, fixed_at=at(0, 40), aircraft="shared")
        movable = team(2, 5, current=at(5, 40), aircraft="shared")
        teams = [fixed, movable]
        _, starts = solve(teams, aircraft_switch_time=0)
        self.assertEqual(at(6), starts[2])
        self.assertEqual([], exact_violations(teams, starts, aircraft_switch_time=0))

    def test_the_origin_is_rounded_up_to_a_whole_minute(self):
        solver = Solver(START + datetime.timedelta(seconds=20), [team(1)], **SETTINGS)
        starts = {t.pk: t.start_time for t in solver.schedule_teams()}
        self.assertEqual(at(1), starts[1])

    def test_two_resource_only_flights_that_clash_do_not_refuse_the_run(self):
        # Flights before Reschedule From, over before it, on one aircraft at the same time: not the new schedule's fault
        first = team(1, fixed_at=at(0), aircraft="shared", resource_only=True)
        second = team(2, fixed_at=at(10), aircraft="shared", resource_only=True)
        solver, starts = solve([first, second, team(3)])
        self.assertEqual([], solver.optimisation_messages)
        self.assertIn(3, starts)

    def test_two_fixed_flights_that_just_touch_do_not_stop_a_run_on_other_resources(self):
        # 60 minute flights on one aircraft at 10:00:30 and 11:30:30 with a 30 minute switch touch exactly; rounded outwards
        # they would overlap by a minute
        first = team(1, fixed_at=at(0, 30), aircraft="shared")
        second = team(2, fixed_at=at(90, 30), aircraft="shared")
        movable = team(3)
        teams = [first, second, movable]
        solver, starts = solve(teams)
        self.assertEqual([], solver.optimisation_messages)
        self.assertEqual(at(0, 30), starts[1])
        self.assertEqual(at(90, 30), starts[2])
        self.assertEqual([], exact_violations(teams, starts))

    def test_two_fixed_flights_that_clash_at_their_real_times_are_reported(self):
        first = team(1, fixed_at=at(0, 30), aircraft="shared")
        second = team(2, fixed_at=at(90, 20), aircraft="shared")
        solver, starts = solve([first, second, team(3)])
        self.assertEqual({}, starts)
        self.assertTrue(any("share the aircraft" in message for message in solver.optimisation_messages))

    def test_touching_tracker_windows_of_two_fixed_flights_are_valid_and_a_second_of_overlap_is_a_clash(self):
        # Lead 15 including the 5 minute finish margin (10 before take-off), switch 15: the first holds the tracker until 65, the
        # second from 75 - 10 = 65: they touch
        settings = dict(tracker_start_lead_time=15, tracker_finish_margin=5, tracker_switch_time=15)
        first = team(1, fixed_at=at(0), tracker="shared")
        touching = team(2, fixed_at=at(75), tracker="shared")
        teams = [first, touching, team(3)]
        solver, starts = solve(teams, **settings)
        self.assertEqual([], solver.optimisation_messages)
        self.assertEqual([], [v for v in exact_violations([first, touching], {1: at(0), 2: at(75)}, **settings)])
        overlapping = team(2, fixed_at=at(74, 59), tracker="shared")
        self.assertTrue(exact_violations([first, overlapping], {1: at(0), 2: at(74, 59)}, **settings))
        solver, starts = solve([first, overlapping, team(3)], **settings)
        self.assertEqual({}, starts)
        self.assertTrue(any("tracker" in message for message in solver.optimisation_messages), solver.optimisation_messages)

    def test_two_fixed_flights_whose_stored_tracker_windows_overlap_are_reported(self):
        # The first lands at 11:00 and holds the tracker until 11:12 (stored); the second takes off at 11:20 with a 15 minute lead
        # (tracking from 11:05): 20 minutes between the take-offs but the windows overlap
        first = team(1, fixed_at=at(0), tracker="shared")
        first.tracker_window = (at(-5), at(72))
        second = team(2, fixed_at=at(80), tracker="shared")
        solver, starts = solve([first, second, team(3)], tracker_start_lead_time=15, tracker_switch_time=0)
        self.assertEqual({}, starts)
        self.assertTrue(any("tracker" in message for message in solver.optimisation_messages), solver.optimisation_messages)

    def test_a_tracker_shared_with_a_fixed_flight_at_a_second_offset_is_separated_exactly(self):
        fixed = team(1, fixed_at=at(0, 20), tracker="shared")
        movable = team(2, tracker="shared")
        teams = [fixed, movable]
        _, starts = solve(teams)
        self.assertEqual([], exact_violations(teams, starts))


@override_settings(SCHEDULER_MAX_SOLVE_SECONDS=3)
class TestRandomInstancesPassTheExactChecker(SimpleTestCase):
    def instance(self, rng):
        count = rng.randint(3, 5)
        teams = []
        for pk in range(1, count + 1):
            fixed = pk <= 2 and rng.random() < 0.7
            teams.append(
                team(
                    pk,
                    flight_time=rng.choice([20, 30, 45, 60]),
                    fixed_at=at(rng.randint(0, 120), rng.randint(0, 59)) if fixed else None,
                    # Some flights share an aircraft, a tracker or a crew member
                    aircraft=rng.choice([None, "shared-aircraft"]),
                    tracker=rng.choice([None, "shared-tracker"]),
                    crew=rng.choice([None, 7]),
                )
            )
        return teams

    def test_every_written_time_is_a_whole_minute_and_passes_the_exact_checker(self):
        rng = random.Random(20261207)
        solved_instances = 0
        for _ in range(14):
            teams = self.instance(rng)
            fixed_starts = {t.pk: t.start_time for t in teams if t.frozen}
            if exact_violations([t for t in teams if t.frozen], fixed_starts):
                continue  # the locked flights clash with each other: nothing to schedule (reported, see another test)
            _, starts = solve(teams)
            self.assertTrue(starts, "a schedule exists for flights that do not clash")
            solved_instances += 1
            self.assertEqual([], exact_violations(teams, starts), starts)
            for t in teams:
                if t.frozen:
                    self.assertEqual(fixed_starts[t.pk], starts[t.pk])
                else:
                    self.assertEqual((0, 0), (starts[t.pk].second, starts[t.pk].microsecond), starts)

            # The same flights, now with that schedule shifted by seconds as the current one: the answer is again whole minutes
            # and passes
            again = [
                team(
                    t.pk,
                    t.flight_time,
                    current=None if t.frozen else starts[t.pk] + datetime.timedelta(seconds=rng.randint(1, 59)),
                    fixed_at=t.start_time if t.frozen else None,
                    aircraft=t.aircraft_registration,
                    tracker=t.tracker_id,
                    crew=t.member1,
                )
                for t in teams
            ]
            _, rerun = solve(again)
            self.assertEqual([], exact_violations(again, rerun), rerun)
            for t in again:
                if not t.frozen:
                    self.assertEqual((0, 0), (rerun[t.pk].second, rerun[t.pk].microsecond), rerun)
        self.assertGreaterEqual(solved_instances, 6)

    def test_a_current_schedule_on_whole_minutes_is_returned_unchanged(self):
        teams = [team(pk, 30, aircraft="shared-aircraft") for pk in (1, 2, 3)]
        _, first = solve(teams)
        again = [team(t.pk, 30, current=first[t.pk], aircraft="shared-aircraft") for t in teams]
        _, rerun = solve(again)
        self.assertEqual(first, rerun)
