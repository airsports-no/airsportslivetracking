"""
The minute marks on the flight order map follow the contestant's gate times, a declared time (2.A4: a time declared for
single turn points) included, not the airspeed. A declared time replaces only the time of the point it is declared for,
so a hidden gate keeps the time the airspeed gives; the marks pass a hidden gate at the pace of the leg it lies on, from
the time of the point before it to the time of the point after it.
"""

import datetime

from django.test import SimpleTestCase

from display.flight_order_and_maps.map_plotter import create_minute_lines_track, minute_mark_gate_times
from display.utilities.coordinate_utilities import calculate_distance_lat_lon
from display.utilities.gate_definitions import FINISHPOINT, SECRETPOINT, STARTINGPOINT, TURNPOINT
from display.waypoint import Waypoint

T0 = datetime.datetime(2026, 12, 27, 6, 23, tzinfo=datetime.timezone.utc)


def at(seconds: float) -> datetime.datetime:
    return T0 + datetime.timedelta(seconds=seconds)


def waypoint(name: str, gate_type: str, longitude: float, procedure_turn: bool = False) -> Waypoint:
    point = Waypoint(name)
    point.type = gate_type
    point.latitude = 60.0
    point.longitude = longitude
    point.is_procedure_turn = procedure_turn
    return point


class TestMinuteMarkGateTimes(SimpleTestCase):
    def setUp(self):
        # SP, a hidden gate halfway to WP 3, WP 3 and FP, evenly spaced along a parallel
        self.track = [
            waypoint("SP", STARTINGPOINT, 11.0),
            waypoint("Secret 1", SECRETPOINT, 11.05),
            waypoint("WP 3", TURNPOINT, 11.1),
            waypoint("FP", FINISHPOINT, 11.2),
        ]

    def test_a_hidden_gate_is_passed_at_the_pace_of_the_declared_time_not_the_airspeed(self):
        # By the airspeed SP to WP 3 takes 120 s; WP 3 is declared at 180 s. The hidden gate keeps its airspeed time (60 s).
        gate_times = {"SP": at(0), "Secret 1": at(60), "WP 3": at(180), "FP": at(240)}
        times = minute_mark_gate_times(gate_times, self.track)
        self.assertEqual(times["SP"], at(0))
        self.assertEqual(times["WP 3"], at(180))
        self.assertEqual(times["FP"], at(240))
        self.assertAlmostEqual((times["Secret 1"] - T0).total_seconds(), 90, delta=0.5)

    def test_without_a_declared_time_the_marks_keep_the_gate_times(self):
        gate_times = {"SP": at(0), "Secret 1": at(60), "WP 3": at(120), "FP": at(240)}
        times = minute_mark_gate_times(gate_times, self.track)
        for name, time in gate_times.items():
            self.assertAlmostEqual((times[name] - time).total_seconds(), 0, delta=0.5, msg=name)

    def test_the_leg_after_a_procedure_turn_starts_after_the_turn(self):
        self.track[0].is_procedure_turn = True
        gate_times = {"SP": at(0), "Secret 1": at(90), "WP 3": at(180), "FP": at(240)}
        times = minute_mark_gate_times(gate_times, self.track)
        # The leg is flown from 60 s (after the turn) to 180 s: the hidden gate halfway is at 120 s
        self.assertAlmostEqual((times["Secret 1"] - T0).total_seconds(), 120, delta=0.5)

    def test_a_procedure_turn_at_a_hidden_gate_is_not_shared_out_as_flying_time(self):
        # A legacy route: SP, a hidden gate with a procedure turn, a second hidden gate, WP 3, evenly spaced. Each leg
        # is flown in 60 s and the turn takes 60 s: WP 3 at 240 s.
        track = [
            waypoint("SP", STARTINGPOINT, 11.0),
            waypoint("Secret 1", SECRETPOINT, 11.05, procedure_turn=True),
            waypoint("Secret 2", SECRETPOINT, 11.1),
            waypoint("WP 3", TURNPOINT, 11.15),
        ]
        times = minute_mark_gate_times({"SP": at(0), "WP 3": at(240)}, track)
        # The hidden gate is reached at 60 s; the turn puts the next one at 60 + 60 + 60 s, so the legs stay equal
        self.assertAlmostEqual((times["Secret 1"] - T0).total_seconds(), 60, delta=0.5)
        self.assertAlmostEqual((times["Secret 2"] - T0).total_seconds(), 180, delta=0.5)

    def test_a_hidden_gate_that_is_not_between_two_timed_points_keeps_its_gate_time(self):
        track = self.track[:2]
        times = minute_mark_gate_times({"SP": at(0), "Secret 1": at(60)}, track)
        self.assertEqual(times["Secret 1"], at(60))

    def test_a_waypoint_without_a_gate_time_has_none(self):
        times = minute_mark_gate_times({"SP": at(0), "WP 3": at(180)}, self.track)
        self.assertNotIn("FP", times)
        self.assertIn("Secret 1", times)


class TestMinuteLinesFollowTheLegTime(SimpleTestCase):
    def test_the_marks_of_a_leg_follow_the_time_between_its_gates_not_the_airspeed(self):
        # 4 NM at 80 kt is 180 s, but WP 3 is declared 240 s after WP 2 (crossed at 26:13)
        start = (60.0, 11.0)
        finish = (60.0, 11.0 + 4 / (60 * 0.5))  # 4 NM east at 60 N (a minute of longitude is 0.5 NM there)
        length = calculate_distance_lat_lon(start, finish)
        wp2_time = T0 + datetime.timedelta(minutes=3, seconds=13)
        lines = create_minute_lines_track([start, finish], 80, 0, 0, wp2_time, T0, leg_total_seconds=240)
        self.assertEqual(
            [timestamp.strftime("%M:%S") for _, _, timestamp in lines], ["27:00", "28:00", "29:00", "30:00"]
        )
        # The last mark (30:00) is 13 s before WP 3: 227 / 240 of the leg, not past it as the airspeed would put it
        mark_line, _, _ = lines[-1]
        mark_centre = ((mark_line[0][1] + mark_line[1][1]) / 2, (mark_line[0][0] + mark_line[1][0]) / 2)
        self.assertAlmostEqual(calculate_distance_lat_lon(start, mark_centre) / length, 227 / 240, delta=0.01)


class TestMinuteSequenceThroughAHiddenGate(SimpleTestCase):
    """A mark that falls on a hidden gate is drawn once: a missing one would give the hidden gate away."""

    def marks(self, hidden_seconds: float, mark_at_hidden: bool) -> list[float]:
        start, hidden, finish = (60.0, 11.0), (60.0, 11.05), (60.0, 11.1)
        before = create_minute_lines_track([start, hidden], 80, 0, 0, at(0), T0, leg_total_seconds=hidden_seconds)
        after = create_minute_lines_track(
            [hidden, finish],
            80,
            0,
            0,
            at(hidden_seconds),
            T0,
            leg_total_seconds=240 - hidden_seconds,
            mark_at_start=mark_at_hidden,
        )
        return [(timestamp - T0).total_seconds() for _, _, timestamp in before + after]

    def test_a_mark_on_a_hidden_gate_is_drawn_once(self):
        # SP at 0 s, the hidden gate interpolated at 120 s, FP at 240 s
        self.assertEqual(self.marks(120, True), [60, 120, 180])

    def test_also_when_the_interpolated_time_is_a_fraction_of_a_second_off(self):
        self.assertEqual(self.marks(119.9999, True), [60, 120, 180])
        self.assertEqual(self.marks(120.0001, True), [60, 120, 180])

    def test_a_visible_gate_has_no_mark_of_its_own(self):
        # A visible gate shows its time instead
        self.assertEqual(self.marks(120, False), [60, 180])
