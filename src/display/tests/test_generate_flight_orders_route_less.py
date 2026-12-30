"""
Flight orders for the task types without a route: 2.A6 and 2.B2 (turnpoint hunts), 2.A7 (circle) and 2.B3 (duration).

They have no starting point, so no starting point time: generate_flight_orders raised AttributeError on
`starting_point_time_local.strftime` and no flight order could be made for a hunt. Their flight order lists what the
task has instead: the compulsory points with the pilot's declared times, the targets with their values and the declared
sequence (hunts), or the points of the task (circle).
"""

import re
from io import BytesIO
from unittest.mock import Mock, patch

import typst
from django.test import TestCase
from PIL import Image

from display.calculators.tests.flight_simulator import (
    build_task,
    circle_route_geojson,
    hunt_route_geojson,
    landing_area_feature,
    runway_gate_feature,
)
from display.calculators.tests.test_simulated_cima_hunt_flights import (
    COMPULSORY,
    SEQUENCE,
    TARGETS,
    declaration,
)
from display.flight_order_and_maps import map_plotter
from display.flight_order_and_maps.generate_flight_orders import generate_flight_orders
from display.utilities.task_types import CIRCLE, DURATION, LIMITED_FUEL_TURNPOINT_HUNT, TURNPOINT_HUNT

_compile_typst = typst.compile
CIRCLE_KINDS = {"circle_start_marker", "circle_center_marker", "circle_entry_marker", "circle_exit_marker"}


def drawn_catalogue_targets(plot_catalogue_targets) -> list[list[dict]]:
    """The targets of every call of a patched plot_catalogue_targets (one call per map drawn)."""
    return [call.args[0] for call in plot_catalogue_targets.call_args_list]


def _fake_tile_response(*args, **kwargs):
    buffer = BytesIO()
    Image.new("RGB", (256, 256), color=(200, 200, 200)).save(buffer, format="PNG")
    response = Mock()
    response.status_code = 200
    response.content = buffer.getvalue()
    response.raise_for_status = Mock()
    return response


@patch("display.flight_order_and_maps.map_plotter.requests.get", side_effect=_fake_tile_response)
class RouteLessFlightOrderTests(TestCase):
    def generate(self, contestant) -> str:
        """The flight order's PDF is made; returns the Typst source it was made from."""
        sources = []

        def compile_and_keep_source(path, **kwargs):
            with open(path) as source:
                sources.append(source.read())
            return _compile_typst(path, **kwargs)

        with patch(
            "display.flight_order_and_maps.generate_flight_orders.typst.compile", side_effect=compile_and_keep_source
        ):
            pdf = generate_flight_orders(contestant)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.pdf = pdf
        return sources[0]

    def page_count(self) -> int:
        """The pages of the PDF last generated (its page objects, which Typst writes uncompressed)."""
        return len(re.findall(rb"/Type\s*/Page(?![s\w])", self.pdf))

    def hunt(self, subtype, declared=None, **options):
        def configure(scorecard):
            scorecard.turnpoint_hunt_sequence_bonus = 250

        task = build_task(
            hunt_route_geojson(compulsory=COMPULSORY, catalogue=TARGETS),
            task_subtype=subtype,
            scorecard_shortcut="CIMA Precision",
            configure_scorecard=configure,
            **options,
        )
        return task.declare(declared) if declared is not None else task

    def test_turnpoint_hunt_lists_the_declared_sequence_times_and_values(self, *_):
        task = self.hunt(TURNPOINT_HUNT, declared=declaration())

        source = self.generate(task.contestant)

        self.assertIn("Compulsory points and targets", source)
        self.assertNotIn("Start Point:", source)
        self.assertNotIn("caption: [Starting point]", source)
        # The declared sequence in order, numbered.
        positions = [source.index(f'"{name}"') for name in SEQUENCE]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('"Compulsory time gate"', source)
        self.assertIn('"Target"', source)
        # CP1 declared at 08:15:00 UTC: 10:15:00 in Oslo in August, worth the time gate value (200); targets worth 100.
        self.assertIn('"CP1", "Compulsory time gate", "-", "-", "-", "200", "10:15:00"', source)
        self.assertIn('"Target", ', source)
        self.assertIn('"100", "-"', source)
        self.assertIn("Sequence bonus: 250 points", source)
        self.assertIn("Fly the points in the order of your declared sequence.", source)

    def test_a_hunt_pilot_map_draws_the_declared_points_once(self, *_):
        task = self.hunt(TURNPOINT_HUNT, declared=declaration())

        with patch.object(
            map_plotter, "plot_catalogue_targets", wraps=map_plotter.plot_catalogue_targets
        ) as plot_catalogue_targets:
            self.generate(task.contestant)

        drawn = drawn_catalogue_targets(plot_catalogue_targets)
        self.assertTrue(drawn)
        for targets in drawn:
            # The declared sequence is drawn as the route: its points are not drawn again as catalogue targets
            self.assertFalse({target["name"] for target in targets} & set(SEQUENCE))

    def test_limited_fuel_hunt_without_a_declaration_lists_every_point(self, *_):
        task = self.hunt(LIMITED_FUEL_TURNPOINT_HUNT)

        source = self.generate(task.contestant)

        self.assertIn("Compulsory points and targets", source)
        for name in ("CP1", "CP2", "CP3", "A", "B"):
            self.assertIn(f'"{name}"', source)
        self.assertIn("No sequence is declared: the points may be flown in any order", source)
        # 2.B2 has no sequence bonus.
        self.assertNotIn("Sequence bonus", source)

    def test_a_hunt_flight_order_has_no_page_with_only_the_generated_time(self, *_):
        """The briefing page of a hunt has no point images to end it, and the rules all but fill it: the line with the
        time the flight order was made, after "Good Luck!", went alone onto the second page (2.B2 tutorial, 2026-12-28).
        The time is in the briefing table, so the briefing page, the points table and the map are three pages."""
        task = self.hunt(LIMITED_FUEL_TURNPOINT_HUNT)
        configuration = task.contestant.navigation_task.flightorderconfiguration
        configuration.include_turning_point_images = False
        configuration.save()

        source = self.generate(task.contestant)

        self.assertIn("[*Generated:*]", source)
        self.assertNotIn("Flight order generated at", source)
        self.assertEqual(self.page_count(), 3)

    def test_limited_fuel_hunt_with_a_declaration_and_fuel_endurance(self, *_):
        task = self.hunt(
            LIMITED_FUEL_TURNPOINT_HUNT,
            declared=declaration(fuel_metadata={"declared_endurance_minutes": 40}),
        )

        source = self.generate(task.contestant)

        self.assertIn('"CP1", "Compulsory time gate", "-", "-", "-", "200", "10:15:00"', source)
        self.assertIn("Your declared sequence is your plan: the points may be flown in any order", source)
        # Take-off 08:05 UTC + 40 minutes = 08:45 UTC, 10:45:00 in Oslo.
        self.assertIn("Declared fuel endurance: 40 minutes. Each gate passed after 10:45:00 costs 100 points.", source)

    def test_circle_lists_its_markers(self, *_):
        task = build_task(circle_route_geojson((60.0, 11.0)), task_subtype=CIRCLE, scorecard_shortcut="CIMA Precision")

        source = self.generate(task.contestant)

        self.assertNotIn("Start Point:", source)
        self.assertIn('"Circle centre (CM)"', source)
        self.assertIn('"Circle start (SP)"', source)
        self.assertIn("(the rings on the map)", source)
        self.assertIn("Fly in a straight line over SP and CM and bank left.", source)
        self.assertIn("between 200 m and 750 m from CM", source)

    def test_the_circle_pilot_map_draws_the_four_markers_and_the_rings(self, *_):
        task = build_task(circle_route_geojson((60.0, 11.0)), task_subtype=CIRCLE, scorecard_shortcut="CIMA Precision")

        with (
            patch.object(
                map_plotter, "plot_catalogue_targets", wraps=map_plotter.plot_catalogue_targets
            ) as plot_catalogue_targets,
            patch.object(map_plotter, "_build_circle_outline", wraps=map_plotter._build_circle_outline) as rings,
        ):
            self.generate(task.contestant)

        drawn = drawn_catalogue_targets(plot_catalogue_targets)
        self.assertTrue(drawn)
        for targets in drawn:
            self.assertEqual(CIRCLE_KINDS, {target["kind"] for target in targets})
        # The minimum and maximum radius around CM on every map drawn
        self.assertEqual({200, 750}, {call.args[1] for call in rings.call_args_list})

    def test_an_adaptive_start_without_a_starting_point_departs_after_the_window_opens(self, *_):
        task = build_task(circle_route_geojson((60.0, 11.0)), task_subtype=CIRCLE, scorecard_shortcut="CIMA Precision")
        contestant = task.contestant
        contestant.adaptive_start = True
        window_opens = contestant.tracker_start_time_local.strftime("%H:%M:%S")

        source = self.generate(contestant)

        self.assertNotIn("Adaptive Start:", source)
        self.assertNotIn('"Adaptive"', source)
        self.assertIn(f'"After {window_opens}"', source)

    def test_duration_with_take_off_and_landing_gates(self, *_):
        start = (60.0, 11.0)
        task = build_task(
            {
                "type": "FeatureCollection",
                "features": [
                    runway_gate_feature("takeoff", start, 0.0),
                    runway_gate_feature("landing", start, 18000.0),
                    landing_area_feature(start, (17000, 19000), (-500, 500)),
                ],
            },
            task_subtype=DURATION,
            scorecard_shortcut="CIMA Duration",
        )

        source = self.generate(task.contestant)

        self.assertIn('"Takeoff gate", "Take-off", "10:05:00"', source)
        self.assertIn('"Landing gate", "Landing", "-"', source)

    def test_a_gates_only_map_draws_the_take_off_and_landing_gates(self, *_):
        start = (60.0, 11.0)
        task = build_task(
            {
                "type": "FeatureCollection",
                "features": [
                    runway_gate_feature("takeoff", start, 0.0),
                    runway_gate_feature("landing", start, 18000.0),
                ],
            },
            task_subtype=DURATION,
            scorecard_shortcut="CIMA Duration",
        )
        drawn = []

        original = map_plotter.plot_runway_gates
        with patch.object(
            map_plotter, "plot_runway_gates", side_effect=lambda *a, **k: drawn.append(original(*a, **k))
        ):
            self.generate(task.contestant)

        self.assertTrue(drawn)
        self.assertTrue(all(count == 2 for count in drawn), drawn)

    def test_duration_with_only_a_landing_area_has_no_points_page(self, *_):
        start = (60.0, 11.0)
        task = build_task(
            {"type": "FeatureCollection", "features": [landing_area_feature(start, (17000, 19000), (-500, 500))]},
            task_subtype=DURATION,
            scorecard_shortcut="CIMA Duration",
        )

        source = self.generate(task.contestant)

        self.assertNotIn("Turning points and time gates", source)
        self.assertNotIn('= #("Points")', source)
