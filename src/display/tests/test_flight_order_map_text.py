"""
Text on the flight order's map page: the map heading must fit the printable width instead of running off both
page edges, and the scale note under the map must be printed as text, not as a quoted Typst string literal.
"""

from types import SimpleNamespace

from django.test import SimpleTestCase

from display.flight_order_and_maps.generate_flight_orders import _typst_map_footer
from display.flight_order_and_maps.map_constants import SCALE_TO_FIT
from display.flight_order_and_maps.map_plotter import wrap_heading_to_width

LONG_HEADING = (
    "Track: 'Elmwood Flight Order Zigzag' - Contestant: 1 - Skipper Slipstream in LN-DM2721 with a long crew name\n"
    "Speed: 105 kt - Wind: 000/00 kt"
)
A4_PORTRAIT_MAP_WIDTH_INCHES = 7.5


class WrapHeadingToWidthTest(SimpleTestCase):
    def test_a_short_heading_is_left_alone(self):
        heading = "Track: 'Route 1' - Contestant: 7 - Pi Lot\nSpeed: 80 kt - Wind: 005/05 kt"
        self.assertEqual(wrap_heading_to_width(heading, A4_PORTRAIT_MAP_WIDTH_INCHES, 11), heading)

    def test_a_long_heading_is_wrapped_between_its_parts_to_fit_the_width(self):
        wrapped = wrap_heading_to_width(LONG_HEADING, A4_PORTRAIT_MAP_WIDTH_INCHES, 11)
        lines = wrapped.split("\n")
        self.assertGreater(len(lines), 2)
        maximum = int(A4_PORTRAIT_MAP_WIDTH_INCHES * 72 * 0.92 / (11 * 0.65))
        self.assertTrue(all(len(line) <= maximum for line in lines), lines)
        self.assertEqual(lines[0], "Track: 'Elmwood Flight Order Zigzag'")
        self.assertTrue(lines[1].startswith("Contestant: 1 - Skipper"), lines)
        self.assertEqual(lines[-1], "Speed: 105 kt - Wind: 000/00 kt")
        # Nothing is lost: the words are all still there, in order (a break between parts drops its " - ").
        self.assertEqual(
            [word for word in wrapped.split() if word != "-"],
            [word for word in LONG_HEADING.split() if word != "-"],
        )

    def test_a_single_part_longer_than_the_width_is_wrapped_within(self):
        heading = "Track: '" + "Very long route name " * 10 + "'"
        lines = wrap_heading_to_width(heading, 3, 11).split("\n")
        maximum = int(3 * 72 * 0.92 / (11 * 0.65))
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= maximum for line in lines), lines)


class MapFooterScaleNoteTest(SimpleTestCase):
    def test_the_scale_note_is_inserted_as_text_not_as_a_quoted_string(self):
        footer = _typst_map_footer(SimpleNamespace(map_scale=250))
        self.assertIn('[#("The scale bar', footer)
        self.assertNotIn('["The scale bar', footer)

    def test_fit_to_page_has_no_scale_note(self):
        footer = _typst_map_footer(SimpleNamespace(map_scale=SCALE_TO_FIT))
        self.assertNotIn("The scale bar", footer)
