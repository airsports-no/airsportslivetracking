"""A gate crossed late or early on a route whose legs hold points without a time of their own.

The points of a curved leg (and hidden gates without a time) lie between the timed gates. Moving a gate in time must
move them with the stretch of the legs on each side, in proportion, or the gate ends up after the next point and the
flight cannot be made. These tests are about the plan (build_plan and TimeOffset) and the track that is sampled from it.
"""

import datetime
import itertools
import math
import random

from django.test import SimpleTestCase

from display.calculators.tests.flight_simulator import gate_crossings, local_point, waypoint
from display.services.synthetic_flight import (
    DeviationError,
    LateralOffset,
    MissGate,
    SkipGate,
    TimeOffset,
    VisitOrder,
    apply_deviations,
    build_plan,
    FlightTooLongError,
    Knot,
    Plan,
    generate_track,
    sample_plan,
)
from display.utilities.coordinate_utilities import Projector

START = datetime.datetime(2020, 8, 1, 8, 11, tzinfo=datetime.timezone.utc)
ORIGIN = (60.0, 11.0)
# name -> (metres east, metres south of SP, seconds after SP or None for a point without a time of its own)
ROUTE = {
    "SP": (0, 0, 0),
    "Curve 1.1": (1500, 300, None),
    "Curve 1.2": (3000, 500, None),
    "Curve 1.3": (4500, 300, None),
    "TP1": (6000, 0, 300),
    "Curve 2.1": (8500, 400, None),
    "TP2": (11000, 0, 560),
    "Curve 3.1": (13500, -400, None),
    "FP": (16000, 0, 860),
}
CURVE_LEG_1 = ["Curve 1.1", "Curve 1.2", "Curve 1.3"]


def route():
    waypoints = [waypoint(name, *local_point(ORIGIN, east, south)) for name, (east, south, _) in ROUTE.items()]
    gate_times = {
        name: START + datetime.timedelta(seconds=seconds)
        for name, (_, _, seconds) in ROUTE.items()
        if seconds is not None
    }
    return waypoints, gate_times


class TimeOffsetOverUntimedPointsTest(SimpleTestCase):
    def setUp(self):
        self.waypoints, self.gate_times = route()
        self.projector = Projector(self.waypoints[0].latitude, self.waypoints[0].longitude)

    def plan(self, *deviations):
        plan = build_plan(self.waypoints, self.gate_times, self.projector)
        apply_deviations(plan, deviations)
        plan.validate()
        return plan

    @staticmethod
    def times(plan):
        return {knot.name: knot.t for knot in plan.knots if knot.name}

    def error_at(self, name, *deviations):
        track = generate_track(self.waypoints, self.gate_times, deviations=deviations)
        found = gate_crossings(self.waypoints, self.gate_times, track, self.projector, [name])[name]
        self.assertEqual(len(found), 1, f"{name} was crossed {len(found)} times")
        return found[0].error_s

    def assertProportions(self, base, moved, before, after, names):
        """The points `names` between the gates `before` and `after` keep their place on the leg between them."""
        for name in names:
            original = (base[name] - base[before]) / (base[after] - base[before])
            now = (moved[name] - moved[before]) / (moved[after] - moved[before])
            self.assertAlmostEqual(now, original, places=9, msg=name)

    def assertInOrder(self, plan):
        times = [knot.t for knot in plan.knots]
        self.assertEqual(times, sorted(set(times)))

    # -- a gate with curves on one side or both -----------------------------------------------------------------

    def test_a_late_start_point_moves_the_curve_points_after_it(self):
        base = self.times(self.plan())
        plan = self.plan(TimeOffset("SP", 30))
        moved = self.times(plan)
        self.assertEqual(moved["SP"], 30)
        self.assertEqual(moved["TP1"], base["TP1"])
        self.assertInOrder(plan)
        self.assertProportions(base, moved, "SP", "TP1", CURVE_LEG_1)
        self.assertGreater(moved["Curve 1.1"], 30)
        self.assertAlmostEqual(self.error_at("SP", TimeOffset("SP", 30)), 30, delta=1)

    def test_an_early_start_point_moves_the_curve_points_after_it(self):
        base = self.times(self.plan())
        plan = self.plan(TimeOffset("SP", -20))
        moved = self.times(plan)
        self.assertEqual(moved["SP"], -20)
        self.assertInOrder(plan)
        self.assertProportions(base, moved, "SP", "TP1", CURVE_LEG_1)
        self.assertAlmostEqual(self.error_at("SP", TimeOffset("SP", -20)), -20, delta=1)

    def test_a_middle_gate_with_curves_on_both_sides(self):
        for seconds in (30, -20):
            with self.subTest(seconds=seconds):
                base = self.times(self.plan())
                plan = self.plan(TimeOffset("TP1", seconds))
                moved = self.times(plan)
                self.assertEqual(moved["TP1"], base["TP1"] + seconds)
                self.assertEqual((moved["SP"], moved["TP2"], moved["FP"]), (base["SP"], base["TP2"], base["FP"]))
                self.assertInOrder(plan)
                self.assertProportions(base, moved, "SP", "TP1", CURVE_LEG_1)
                self.assertProportions(base, moved, "TP1", "TP2", ["Curve 2.1"])
                self.assertAlmostEqual(self.error_at("TP1", TimeOffset("TP1", seconds)), seconds, delta=1)

    def test_a_late_and_an_early_finish_point(self):
        for seconds in (30, -20):
            with self.subTest(seconds=seconds):
                base = self.times(self.plan())
                plan = self.plan(TimeOffset("FP", seconds))
                moved = self.times(plan)
                self.assertEqual(moved["FP"], base["FP"] + seconds)
                self.assertInOrder(plan)
                self.assertProportions(base, moved, "TP2", "FP", ["Curve 3.1"])
                self.assertAlmostEqual(self.error_at("FP", TimeOffset("FP", seconds)), seconds, delta=1)

    def test_two_gates_late_at_once(self):
        base = self.times(self.plan())
        plan = self.plan(TimeOffset("SP", 30), TimeOffset("TP1", -20), TimeOffset("TP2", 15))
        moved = self.times(plan)
        self.assertEqual((moved["SP"], moved["TP1"], moved["TP2"]), (30, base["TP1"] - 20, base["TP2"] + 15))
        self.assertInOrder(plan)

    def test_the_lead_in_is_not_moved_by_a_late_start_point(self):
        base = build_plan(self.waypoints, self.gate_times, self.projector)
        plan = self.plan(TimeOffset("SP", 30))
        self.assertEqual(plan.knots[0].t, base.knots[0].t)
        self.assertEqual(plan.knots[-1].t, base.knots[-1].t)

    def test_only_the_gates_with_a_time_are_timed(self):
        plan = build_plan(self.waypoints, self.gate_times, self.projector)
        timed = [knot.name for knot in plan.knots if knot.timed and knot.name]
        self.assertEqual(timed, ["SP", "TP1", "TP2", "FP"])

    # -- the offset of a point without a time of its own does not depend on the order of the offsets -------------------

    def test_an_offset_of_a_point_without_a_time_is_from_its_scheduled_time_in_whatever_order_it_is_given(self):
        base = self.times(self.plan())
        scheduled = base["Curve 1.2"]
        offsets = [TimeOffset("Curve 1.2", 10), TimeOffset("TP1", 20)]
        for given in (offsets, offsets[::-1]):
            with self.subTest(order=[deviation.gate for deviation in given]):
                plan = self.plan(*given)
                moved = self.times(plan)
                self.assertEqual(moved["Curve 1.2"], scheduled + 10)
                self.assertEqual(moved["TP1"], base["TP1"] + 20)
                # the neighbours without an offset of their own are re-timed in proportion to the stretched leg
                self.assertAlmostEqual(
                    moved["Curve 1.1"], base["Curve 1.1"] * (base["TP1"] + 20) / base["TP1"], places=9
                )
                self.assertInOrder(plan)

    def test_the_same_flight_whatever_the_order_of_the_deviations(self):
        offsets = [
            TimeOffset("Curve 1.2", -15),
            TimeOffset("SP", 25),
            TimeOffset("Curve 2.1", 12),
            TimeOffset("TP2", -30),
        ]
        first = generate_track(self.waypoints, self.gate_times, deviations=offsets)
        for given in (offsets[::-1], [offsets[2], offsets[0], offsets[3], offsets[1]]):
            second = generate_track(self.waypoints, self.gate_times, deviations=given)
            self.assertEqual(
                [(p.time, p.latitude, p.longitude) for p in first], [(p.time, p.latitude, p.longitude) for p in second]
            )

    def sharp_plan(self, *deviations):
        """A route with curve points and a sharp turn (at TP2, which is flown on past), with the offsets applied."""
        origin = ORIGIN
        points = {
            "SP": (0, 0, 0),
            "Curve 1": (1500, 300, None),
            "TP1": (3000, 0, 200),
            "TP2": (6000, 0, 400),
            "Curve 2": (5500, -700, None),
            "FP": (4500, -1500, 600),
        }
        waypoints = [waypoint(name, *local_point(origin, east, south)) for name, (east, south, _) in points.items()]
        gate_times = {
            name: START + datetime.timedelta(seconds=seconds)
            for name, (_, _, seconds) in points.items()
            if seconds is not None
        }
        plan = build_plan(waypoints, gate_times, Projector(*origin), overfly_turns_deg=90.0)
        self.assertTrue([knot for knot in plan.knots if knot.overfly_of], "no sharp turn in the route")
        apply_deviations(plan, deviations)
        plan.validate()
        return plan

    def test_the_flight_is_the_same_for_every_order_of_three_offsets(self):
        offsets = [TimeOffset("SP", 20), TimeOffset("TP2", 40), TimeOffset("FP", -25)]
        shapes = {}
        for given in itertools.permutations(offsets):
            plan = self.sharp_plan(*given)
            self.assertInOrder(plan)
            order = tuple(deviation.gate for deviation in given)
            shapes[order] = [(knot.name, knot.overfly_of, knot.t) for knot in plan.knots]
        self.assertEqual(len(shapes), 6)
        reference = next(iter(shapes.values()))
        for order, shape in shapes.items():
            self.assertEqual(shape, reference, order)
        times = {name: t for name, _, t in reference if name}
        self.assertEqual((times["SP"], times["TP2"], times["FP"]), (20, 440, 575))

    def test_the_final_gate_times_decide_and_the_point_flown_on_is_shortened_whichever_gate_moved(self):
        base = self.sharp_plan()
        gate_at = next(k.t for k in base.knots if k.name == "TP2")
        flown = next(k.t for k in base.knots if k.overfly_of == "TP2")
        delay = flown - gate_at
        # TP2 40 s late and FP 159 s early: the gates are at 440 s and 441 s, which is in order; the old check compared
        # the point flown on past TP2 (its full delay) with FP and refused it
        self.assertGreater(delay, 1.0)
        for given in itertools.permutations([TimeOffset("TP2", 40), TimeOffset("FP", -159)]):
            plan = self.sharp_plan(*given)
            times = {k.name: k.t for k in plan.knots if k.name}
            self.assertEqual((times["TP2"], times["FP"]), (440, 441))
            self.assertAlmostEqual(next(k.t for k in plan.knots if k.overfly_of == "TP2"), 440.5, places=9)
            self.assertInOrder(plan)
        # the full delay is kept when it fits
        plan = self.sharp_plan(TimeOffset("TP2", 40), TimeOffset("FP", -100))
        self.assertAlmostEqual(next(k.t for k in plan.knots if k.overfly_of == "TP2"), 440 + delay, places=9)
        # and gates that really collide are still refused
        with self.assertRaises(DeviationError):
            self.sharp_plan(TimeOffset("TP2", 40), TimeOffset("FP", -160))
        with self.assertRaises(DeviationError):
            self.sharp_plan(TimeOffset("TP2", 200))

    def test_the_point_flown_on_past_a_gate_keeps_its_delay_whatever_the_order(self):
        base = self.sharp_plan()
        gate_at = next(k.t for k in base.knots if k.name == "TP2")
        delay = next(k.t for k in base.knots if k.overfly_of == "TP2") - gate_at
        for given in itertools.permutations([TimeOffset("TP2", 20), TimeOffset("FP", 50)]):
            plan = self.sharp_plan(*given)
            gate = next(k.t for k in plan.knots if k.name == "TP2")
            flown_on = next(k.t for k in plan.knots if k.overfly_of == "TP2")
            self.assertAlmostEqual(flown_on - gate, delay, places=9)

    def test_consecutive_gates_can_both_be_late_by_more_than_the_gap_to_the_old_time_of_the_next(self):
        # SP at 0 s, TP1 at 300 s and TP2 at 560 s: SP 320 s late (past the old time of TP1) and TP1 200 s late is 320 and 500 s
        for given in itertools.permutations([TimeOffset("SP", 320), TimeOffset("TP1", 200)]):
            plan = self.plan(*given)
            self.assertEqual((self.times(plan)["SP"], self.times(plan)["TP1"]), (320, 500))
            self.assertInOrder(plan)

    def test_a_real_collision_of_two_offsets_is_refused_in_every_order_with_the_gate_and_the_room(self):
        # TP1 at 300 s, TP2 at 560 s: TP1 260 s late is at TP2's time
        for given in itertools.permutations([TimeOffset("TP1", 270), TimeOffset("TP2", 10)]):
            with self.assertRaises(DeviationError) as raised:
                self.plan(*given)
            self.assertEqual(
                str(raised.exception),
                "TP1 cannot be 270 s late: the next timed point, TP2, is only 270 s after it. Choose less than 270 s.",
            )

    def test_the_time_offsets_are_applied_to_a_generator_of_deviations_too(self):
        plan = build_plan(self.waypoints, self.gate_times, self.projector)
        apply_deviations(plan, (item for item in [TimeOffset("TP1", 20), TimeOffset("SP", 10)]))
        self.assertEqual((self.times(plan)["SP"], self.times(plan)["TP1"]), (10, 320))

    def test_an_offset_that_is_not_a_number_is_refused(self):
        for seconds in (float("nan"), float("inf")):
            with self.subTest(seconds=seconds):
                with self.assertRaisesRegex(DeviationError, "not a number of seconds"):
                    self.plan(TimeOffset("TP1", seconds))
                with self.assertRaisesRegex(DeviationError, "not a number of seconds"):
                    self.plan(TimeOffset("Curve 1.2", seconds))
        with self.assertRaisesRegex(DeviationError, "not a number of metres"):
            self.plan(LateralOffset("TP1", float("nan")))

    def test_a_gate_that_took_another_slot_is_offset_from_that_slot(self):
        base = self.times(self.plan())
        plan = self.plan(VisitOrder(["Curve 1.2", "Curve 1.1"]), TimeOffset("Curve 1.2", 5))
        moved = self.times(plan)
        # Curve 1.2 now flies in the place of Curve 1.1 and is 5 s late there; Curve 1.1 follows in the other's place
        self.assertEqual(moved["Curve 1.2"], base["Curve 1.1"] + 5)
        self.assertEqual(moved["Curve 1.1"], base["Curve 1.2"])
        self.assertInOrder(plan)

    # -- gate times that cannot be flown --------------------------------------------------------------------------

    def test_two_gates_with_the_same_time_are_a_gate_time_error_and_not_a_division_by_zero(self):
        gate_times = dict(self.gate_times)
        gate_times["TP1"] = gate_times["SP"]
        gate_times["TP2"] = gate_times["SP"]
        gate_times["FP"] = gate_times["SP"]
        with self.assertRaisesRegex(ValueError, "Gate times are not increasing between"):
            build_plan(self.waypoints, gate_times, self.projector)

    # -- as before where there is nothing to re-time ------------------------------------------------------------

    def test_without_untimed_points_only_the_gate_moves(self):
        waypoints = [w for w in self.waypoints if not w.name.startswith("Curve")]
        base = build_plan(waypoints, self.gate_times, self.projector)
        plan = build_plan(waypoints, self.gate_times, self.projector)
        TimeOffset("TP1", 30).apply(plan)
        self.assertEqual(
            [(knot.name, knot.t) for knot in plan.knots],
            [(knot.name, knot.t + (30 if knot.name == "TP1" else 0)) for knot in base.knots],
        )

    def test_the_point_flown_on_past_a_sharp_turn_moves_with_its_gate(self):
        plan = build_plan(self.waypoints, self.gate_times, self.projector, overfly_turns_deg=5.0)
        overflown = [knot for knot in plan.knots if knot.overfly_of == "TP1"]
        self.assertTrue(overflown, "TP1 has no point flown on past it")
        base_times = {id(knot): knot.t for knot in plan.knots}
        TimeOffset("TP1", 30).apply(plan)
        plan.validate()
        for knot in overflown:
            self.assertEqual(knot.t, base_times[id(knot)] + 30)
            self.assertFalse(knot.timed)

    # -- an offset that cannot fit ------------------------------------------------------------------------------

    def test_a_late_gate_that_would_pass_the_next_timed_gate_says_so(self):
        with self.assertRaises(DeviationError) as raised:
            self.plan(TimeOffset("TP1", 400))
        self.assertEqual(
            str(raised.exception),
            "TP1 cannot be 400 s late: the next timed point, TP2, is only 260 s after it. Choose less than 260 s.",
        )

    def test_an_early_gate_that_would_pass_the_previous_timed_gate_says_so(self):
        with self.assertRaises(DeviationError) as raised:
            self.plan(TimeOffset("TP1", -400))
        self.assertEqual(
            str(raised.exception),
            "TP1 cannot be 400 s early: the previous timed point, SP, is only 300 s before it. Choose less than 300 s.",
        )

    def test_the_lead_in_and_the_lead_out_limit_the_first_and_the_last_gate(self):
        with self.assertRaisesRegex(DeviationError, r"SP cannot be 70 s early: the previous timed point, the lead-in"):
            self.plan(TimeOffset("SP", -70))
        with self.assertRaisesRegex(DeviationError, r"FP cannot be 70 s late: the next timed point, the lead-out"):
            self.plan(TimeOffset("FP", 70))

    def test_the_largest_offset_that_fits_is_below_the_distance_to_the_neighbour(self):
        self.plan(TimeOffset("TP1", 259))
        with self.assertRaises(DeviationError):
            self.plan(TimeOffset("TP1", 260))

    # -- the other deviations of a gate on a leg with curve points ----------------------------------------------

    def test_a_missed_gate_next_to_curve_points_is_not_crossed_and_the_flight_is_made(self):
        for name in ("SP", "TP1"):
            with self.subTest(gate=name):
                track = generate_track(self.waypoints, self.gate_times, deviations=[MissGate(name, margin_m=150)])
                found = gate_crossings(self.waypoints, self.gate_times, track, self.projector, [name])[name]
                self.assertEqual(found, [])

    def test_a_gate_flown_wide_next_to_curve_points_is_made_and_still_crossed_within_its_width(self):
        # gates are 1 NM wide: 500 m is inside
        for name in ("SP", "TP1"):
            with self.subTest(gate=name):
                track = generate_track(self.waypoints, self.gate_times, deviations=[LateralOffset(name, 500)])
                found = gate_crossings(self.waypoints, self.gate_times, track, self.projector, [name])[name]
                self.assertEqual(len(found), 1)
                self.assertAlmostEqual(found[0].error_s, 0, delta=1.5)

    def test_a_skipped_gate_next_to_curve_points_is_made(self):
        # Not "not crossed": the curve points on both sides lie so near the gate that the track still cuts its line.
        # A skipped point is a catalogue point of a contract or hunt task, never a gate on a curved leg.
        track = generate_track(self.waypoints, self.gate_times, deviations=[SkipGate("TP1")])
        self.assertTrue(track)

    def test_a_late_gate_after_a_skipped_one_fits_between_the_gates_that_remain(self):
        plan = self.plan(SkipGate("TP1"), TimeOffset("TP2", 30))
        self.assertNotIn("TP1", self.times(plan))
        self.assertInOrder(plan)


class TimeOffsetWhenTheContestantHasTimesForEveryPointTest(TimeOffsetOverUntimedPointsTest):
    """The gate times of a real contestant hold a time for the curve points too (where the aircraft is expected to be);
    what makes a gate a time gate is the waypoint's `time_check`."""

    def setUp(self):
        super().setUp()
        expected = build_plan(self.waypoints, self.gate_times, self.projector)
        self.gate_times = {
            knot.name: START + datetime.timedelta(seconds=knot.t) for knot in expected.knots if knot.name
        }
        for item in self.waypoints:
            item.time_check = ROUTE[item.name][2] is not None

    def test_the_curve_points_are_not_time_gates(self):
        plan = build_plan(self.waypoints, self.gate_times, self.projector)
        self.assertEqual([knot.name for knot in plan.knots if knot.timed and knot.name], ["SP", "TP1", "TP2", "FP"])


class SamplePlanLimitTest(SimpleTestCase):
    """The limit counts the positions that are made, with the boundary rule of the sampling."""

    def plan(self, start, end):
        return Plan([Knot(0.0, 0.0, start), Knot(1000.0, 0.0, end)], Projector(*ORIGIN), START)

    def test_exactly_the_limit_is_accepted_and_one_more_is_refused(self):
        # grid points at 0.5, 1.5, ...: from -59.5 to 24940.5 is 25,001 positions, from -59.5 to 24939.5 is 25,000
        self.assertEqual(len(sample_plan(self.plan(-59.5, 24939.5))), 25000)
        with self.assertRaises(FlightTooLongError):
            sample_plan(self.plan(-59.5, 24940.5))

    def test_a_plan_a_fraction_longer_than_the_limit_that_makes_exactly_the_limit_is_accepted(self):
        self.assertEqual(len(sample_plan(self.plan(0.0, 25000.25))), 25000)


def enumerated_by_the_old_loop(times, interval_s, sample_offset_s):
    """The sample times of the loop before the count and the loop shared one last index."""
    n = math.ceil((times[0] - sample_offset_s) / interval_s - 1e-9)
    found = []
    while True:
        t = sample_offset_s + n * interval_s
        n += 1
        if t > times[-1] + 1e-9:
            return found
        found.append(t)


class SamplePlanSameSamplesTest(SimpleTestCase):
    def plan(self, start, end):
        return Plan([Knot(0.0, 0.0, start), Knot(1000.0, 0.0, end)], Projector(*ORIGIN), START)

    def test_the_count_and_the_loop_agree_where_the_division_rounds_the_other_way(self):
        # the sample at 0.7 passes the end check of the loop (0.7 <= 0.7 - 1e-9 + 1e-9), but the division gives 0
        plan = self.plan(0.5, 0.7 - 1e-9)
        self.assertEqual(len(sample_plan(plan, interval_s=0.2, sample_offset_s=0.5)), 2)
        with self.assertRaises(FlightTooLongError):
            sample_plan(plan, interval_s=0.2, sample_offset_s=0.5, maximum_positions=1)

    def test_the_samples_are_those_of_the_old_loop_for_a_spread_of_plans(self):
        rng = random.Random(7)
        starts = [-59.5, 0.0, 0.5, 1.0, 12.3, 0.1 + 0.2, 0.7 - 1e-9]
        for _ in range(400):
            start = rng.choice(starts) + rng.choice([0.0, 1e-9, -1e-9, 1e-12, rng.uniform(0, 3)])
            end = start + rng.choice([0.0, 0.2, 0.7, 1.0, 5.0, rng.uniform(0, 300), 1e-9, 2e-9, 0.2 - 1e-9])
            if end <= start:
                end = start + 0.001
            interval = rng.choice([1.0, 0.2, 0.1, 0.25, 0.3, 2.0])
            offset = rng.choice([0.5, 0.0, 0.1, 0.25, 0.7])
            plan = self.plan(start, end)
            expected = enumerated_by_the_old_loop([start, end], interval, offset)
            got = sample_plan(plan, interval_s=interval, sample_offset_s=offset)
            self.assertEqual(
                [(p.time - START).total_seconds() for p in got],
                [(START + datetime.timedelta(seconds=t) - START).total_seconds() for t in expected],
                (start, end, interval, offset),
            )
