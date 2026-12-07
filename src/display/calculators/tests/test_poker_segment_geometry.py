import datetime
from types import SimpleNamespace

from django.test import SimpleTestCase

from display.calculators.calculator_utilities import closest_approach_of_segment_to_point
from display.calculators.poker_calculator import (
    POKER_MAX_SEGMENT_GAP,
    POKER_MAX_SEGMENT_SPEED_MS,
    PokerCalculator,
)
from display.utilities.coordinate_utilities import Projector

T0 = datetime.datetime(2026, 12, 7, 10, 0, 0, tzinfo=datetime.timezone.utc)


def pos(x, y, seconds):
    return SimpleNamespace(projected_x=x, projected_y=y, time=T0 + datetime.timedelta(seconds=seconds))


class SegmentClosestApproachTest(SimpleTestCase):
    def test_segment_through_circle_with_both_ends_outside(self):
        distance, fraction = closest_approach_of_segment_to_point(-100, 0, 100, 0, 0, 0)
        self.assertAlmostEqual(distance, 0)
        self.assertAlmostEqual(fraction, 0.5)

    def test_tangent_just_outside_and_just_inside(self):
        distance, _ = closest_approach_of_segment_to_point(-100, 21, 100, 21, 0, 0)
        self.assertGreater(distance, 20)
        distance, _ = closest_approach_of_segment_to_point(-100, 19.9, 100, 19.9, 0, 0)
        self.assertLessEqual(distance, 20)

    def test_end_inside_and_clamping_beyond_the_ends(self):
        distance, fraction = closest_approach_of_segment_to_point(5, 0, 100, 0, 0, 0)
        self.assertAlmostEqual(distance, 5)
        self.assertEqual(fraction, 0)
        # The circle lies on the line but beyond the end of the segment: not reached.
        distance, fraction = closest_approach_of_segment_to_point(-100, 0, -50, 0, 0, 0)
        self.assertAlmostEqual(distance, 50)
        self.assertEqual(fraction, 1)

    def test_zero_length_segment(self):
        self.assertEqual(closest_approach_of_segment_to_point(3, 4, 3, 4, 0, 0), (5.0, 0.0))

    def test_usable_segment_guards(self):
        usable = PokerCalculator.usable_segment
        self.assertEqual(usable(pos(0, 0, 0), pos(100, 0, 2)), (0, 0))
        self.assertIsNone(usable(None, pos(100, 0, 2)))
        # A long reception gap is not bridged, even if the speed is plausible.
        gap = POKER_MAX_SEGMENT_GAP.total_seconds()
        self.assertIsNotNone(usable(pos(0, 0, 0), pos(10, 0, gap)))
        self.assertIsNone(usable(pos(0, 0, 0), pos(10, 0, gap + 1)))
        # A jump implying an impossible ground speed is not a flown segment.
        self.assertIsNone(usable(pos(0, 0, 0), pos(POKER_MAX_SEGMENT_SPEED_MS * 2 + 10, 0, 2)))
        # Out of order or simultaneous positions.
        self.assertIsNone(usable(pos(0, 0, 5), pos(10, 0, 5)))
        self.assertIsNone(usable(pos(0, 0, 5), pos(10, 0, 4)))

    def test_projection_keeps_metres_at_high_latitude_and_across_the_antimeridian(self):
        # The segment geometry works in the projector's local metric plane, so longitude wrap and latitude
        # convergence are handled by the projection: a 0.002 degree hop across 180 degrees is ~100 m at 60 N.
        projector = Projector(60.0, 179.999)
        a = projector.project_point(60.0, 179.999)
        b = projector.project_point(60.0, -179.999)
        centre = projector.project_point(60.0, 180.0)
        distance, fraction = closest_approach_of_segment_to_point(
            a.projected_x, a.projected_y, b.projected_x, b.projected_y, centre.projected_x, centre.projected_y
        )
        self.assertLess(distance, 5)
        self.assertGreater(fraction, 0.3)
        self.assertLess(fraction, 0.7)
