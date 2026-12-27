"""
Text on the flight order's map page: the map heading must fit the printable width instead of running off both
page edges, and the scale note under the map must be printed as text, not as a quoted Typst string literal.
"""

from types import SimpleNamespace

from django.test import SimpleTestCase

from display.flight_order_and_maps.generate_flight_orders import _typst_map_footer
from display.flight_order_and_maps.map_constants import SCALE_TO_FIT
from display.flight_order_and_maps.map_plotter import map_heading_parts, wrap_heading_to_width

A4_PORTRAIT_MAP_WIDTH_INCHES = 7.5


class Flyer:
    air_speed = 105
    wind_direction = 0
    wind_speed = 0

    def __init__(self, name):
        self.name = name

    def __str__(self):
        return self.name


def words(text):
    return [word for word in text.split() if word != "-"]


class WrapHeadingToWidthTest(SimpleTestCase):
    def heading(self, contestant_name, route_name="Elmwood Flight Order Zigzag", width=A4_PORTRAIT_MAP_WIDTH_INCHES):
        return wrap_heading_to_width(map_heading_parts(route_name, Flyer(contestant_name)), width, 11)

    def test_a_short_heading_is_left_alone(self):
        self.assertEqual(
            self.heading("7 - Pi Lot", route_name="Route 1"),
            "Track: 'Route 1' - Contestant: 7 - Pi Lot\nSpeed: 105 kt - Wind: 000/00 kt",
        )

    def test_a_long_heading_is_wrapped_between_its_parts_to_fit_the_width(self):
        name = "1 - Skipper Slipstream in LN-DM2721 with a long crew name"
        lines = self.heading(name).split("\n")
        maximum = int(A4_PORTRAIT_MAP_WIDTH_INCHES * 72 * 0.92 / (11 * 0.65))
        self.assertTrue(all(len(line) <= maximum for line in lines), lines)
        self.assertEqual(
            lines,
            [
                "Track: 'Elmwood Flight Order Zigzag'",
                f"Contestant: {name}",
                "Speed: 105 kt - Wind: 000/00 kt",
            ],
        )

    def test_a_name_that_looks_like_a_field_keeps_its_dash(self):
        # The heading is built from its fields; a " - Sector: " in a name is not a field boundary.
        name = "1 - Skipper Slipstream - Sector: North in LN-DM2721"
        heading = self.heading(name)
        self.assertIn(f"Contestant: {name}", heading)
        self.assertEqual(
            words(heading),
            words(f"Track: 'Elmwood Flight Order Zigzag' Contestant: {name} Speed: 105 kt Wind: 000/00 kt"),
        )

    def test_a_single_part_longer_than_the_width_is_wrapped_within(self):
        track = "Track: '" + "Very long route name - Sector: A " * 6 + "'"
        lines = wrap_heading_to_width([[track]], 3, 11).split("\n")
        maximum = int(3 * 72 * 0.92 / (11 * 0.65))
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= maximum for line in lines), lines)
        # Wrapping within a part only moves line breaks; every character of the track title is kept.
        self.assertEqual(" ".join(lines).split(), track.split())


class MapFooterScaleNoteTest(SimpleTestCase):
    def test_the_scale_note_is_inserted_as_text_not_as_a_quoted_string(self):
        footer = _typst_map_footer(SimpleNamespace(map_scale=250))
        self.assertIn('[#("The scale bar', footer)
        self.assertNotIn('["The scale bar', footer)

    def test_fit_to_page_has_no_scale_note(self):
        footer = _typst_map_footer(SimpleNamespace(map_scale=SCALE_TO_FIT))
        self.assertNotIn("The scale bar", footer)
