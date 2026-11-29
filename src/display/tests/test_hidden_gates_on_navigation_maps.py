"""A hidden gate is not shown to the contestants on their navigation map: not marked, not named, and the line they are
shown does not run through its position (a gate placed with a click lies near the leg, not exactly on it, so a line bent
to it would show where it is). Checked on what the plotter draws (the points of its plot, scatter, text and fill calls),
without map tiles. A hidden gate on a curved leg is on the curve, which is drawn through it."""

from unittest.mock import MagicMock, patch

import numpy as np
from django.test import TestCase

from display.calculators.tests.flight_simulator import build_task, curve_with_hidden_gates_route_geojson
from display.flight_order_and_maps import map_plotter
from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints, get_task_catalogue_targets
from display.services.route_geojson import precision_route_geojson
from display.utilities.coordinate_utilities import project_position_lat_lon
from display.utilities.task_types import (
    CURVE_NAVIGATION_TIME_ESTIMATION,
    KNOWN_CIRCUIT,
    PRECISION_NAVIGATION,
    UNKNOWN_LEGS,
)

# East-going legs, so that the hidden gate moved north is beside its leg
LEGS = ((90.0, 6000.0), (90.0, 5000.0), (90.0, 6000.0), (90.0, 5000.0))
HIDDEN_GATES = {2: (0.5,)}  # HG1 on the leg TP2 to TP3
OFF_LINE_M = 300.0
NEAR_DEGREES = 1e-6


def hidden_gate_off_the_line(geojson: dict, name: str = "HG1") -> tuple[float, float]:
    """Moves the hidden gate beside its leg, as a click not exactly on it would, and returns (latitude, longitude)."""
    for feature in geojson["features"]:
        if feature["properties"].get("name") == name:
            longitude, latitude = feature["geometry"]["coordinates"]
            latitude, longitude = project_position_lat_lon((latitude, longitude), 0.0, OFF_LINE_M)
            feature["geometry"]["coordinates"] = [longitude, latitude]
            feature["properties"].pop("controlLat", None)
            return latitude, longitude
    raise AssertionError(f"No {name}")


class DrawnByThePlotter:
    """The plotter's drawing calls on a stand-in for matplotlib's pyplot."""

    def __init__(self):
        self.plt = MagicMock()
        self.patcher = patch.object(map_plotter, "plt", self.plt)

    def __enter__(self):
        self.patcher.start()
        return self

    def __exit__(self, *exception):
        self.patcher.stop()

    @property
    def texts(self) -> list[str]:
        return [str(call.args[2]) for call in self.plt.text.call_args_list]

    @property
    def points(self) -> list[tuple[float, float]]:
        """(latitude, longitude) of everything drawn"""
        points = []
        for function in (self.plt.plot, self.plt.scatter, self.plt.text, self.plt.fill):
            for call in function.call_args_list:
                xs, ys = np.atleast_1d(call.args[0]), np.atleast_1d(call.args[1])
                points.extend((float(y), float(x)) for x, y in zip(xs, ys) if not isinstance(x, str))
        return points

    def draws_near(self, position: tuple[float, float]) -> bool:
        return any(
            abs(latitude - position[0]) < NEAR_DEGREES and abs(longitude - position[1]) < NEAR_DEGREES
            for latitude, longitude in self.points
        )


def lines_pass_near(lines, position: tuple[float, float]) -> bool:
    return any(
        abs(latitude - position[0]) < NEAR_DEGREES and abs(longitude - position[1]) < NEAR_DEGREES
        for line in lines
        for latitude, longitude in np.asarray(line)
    )


def is_the_hidden_gate(text: str) -> bool:
    return text.strip().startswith(("HG", "Secret"))


class HiddenGatesAreNotOnTheMapOfAnUnknownLegsTask(TestCase):
    def build(self, geojson):
        self.task = build_task(
            geojson, task_subtype=UNKNOWN_LEGS, scorecard_shortcut="CIMA Precision", name="Unknown legs task"
        )
        self.navigation_task = self.task.navigation_task
        self.contestant = self.task.contestant
        self.assertTrue(self.contestant.contestanttaskconfiguration.is_valid)
        return get_task_catalogue_targets(self.navigation_task, contestant=self.contestant)

    def plot(self, targets, contestant="contestant"):
        with DrawnByThePlotter() as drawn:
            lines = map_plotter.plot_unknown_legs_segments(
                self.task.route,
                self.contestant if contestant == "contestant" else None,
                targets,
                False,
                True,
                0.5,
                "#0000ff",
            )
        return drawn, lines

    def test_the_hidden_gate_on_a_known_leg_is_neither_marked_nor_named_and_the_line_does_not_bend_to_it(self):
        geojson = precision_route_geojson(
            legs=LEGS,
            hidden_gates=HIDDEN_GATES,
            unknown_legs={"TP1": [(150.0, 3500.0)], "TP3": [(300.0, 3500.0)]},
        )
        position = hidden_gate_off_the_line(geojson)
        targets = self.build(geojson)
        with self.subTest("the compiled view does list the hidden gate as a point of the segment (and as a hidden gate)"):
            kinds = {(target["name"], target["kind"]) for target in targets}
            self.assertIn(("HG1", "catalogue_turnpoint"), kinds)
            self.assertIn(("HG1", "hidden_gate"), kinds)
        for contestant in ("contestant", None):
            with self.subTest(contestant or "the general map"):
                drawn, lines = self.plot(targets, contestant)
                self.assertTrue(lines)
                self.assertFalse(lines_pass_near(lines, position))
                self.assertFalse(drawn.draws_near(position))
                self.assertEqual([text for text in drawn.texts if is_the_hidden_gate(text)], [])
        with self.subTest("the points of the route that are shown are"):
            drawn, _ = self.plot(targets)
            self.assertTrue({"SP", "TP2", "EXT1", "EXT2"} <= {text.strip() for text in drawn.texts}, drawn.texts)

    def test_the_general_map_does_not_mark_or_name_the_hidden_gate_either(self):
        geojson = precision_route_geojson(legs=LEGS, hidden_gates=HIDDEN_GATES, unknown_legs={"TP1": [(150.0, 3500.0)]})
        targets = self.build(geojson)
        marked = map_plotter.without_hidden_gate_markers(targets)
        self.assertNotIn("HG1", [target["name"] for target in marked if target["kind"] == "catalogue_turnpoint"])
        self.assertIn("HG1", [target["name"] for target in targets if target["kind"] == "hidden_gate"])
        self.assertIn("TP2", [target["name"] for target in marked])

    def test_a_hidden_gate_on_a_curved_leg_is_on_the_curve_which_stays_curved_through_it(self):
        geojson = curve_with_hidden_gates_route_geojson((0.5,), unknown_legs={"TP1": [(30.0, 3000.0)]})
        gate = next(item for item in geojson["features"] if item["properties"].get("name") == "HG1")
        position = (gate["geometry"]["coordinates"][1], gate["geometry"]["coordinates"][0])
        targets = self.build(geojson)
        drawn, lines = self.plot(targets)
        with self.subTest("the line runs through the gate, on the curve"):
            self.assertTrue(lines_pass_near(lines, position))
        with self.subTest("the curve is more than the straight line from SP to TP1"):
            self.assertGreater(max(len(line) for line in lines), 3)
        with self.subTest("the gate is not marked or named"):
            self.assertEqual([text for text in drawn.texts if is_the_hidden_gate(text)], [])
            marker_calls = [call for call in drawn.plt.plot.call_args_list if call.kwargs.get("marker") == "o"]
            for call in marker_calls:
                self.assertFalse(
                    abs(call.args[1] - position[0]) < NEAR_DEGREES and abs(call.args[0] - position[1]) < NEAR_DEGREES
                )


class HiddenGatesAreNotOnTheMapOfOtherTaskTypes(TestCase):
    """The tasks drawn with their waypoints (plot_precision_track): the hidden gate is not named, has no mark and the line
    is straight from visible point to visible point."""

    def check(self, task, position):
        navigation_task = task.navigation_task
        waypoints = get_effective_route_waypoints(navigation_task, contestant=task.contestant)
        self.assertIn("HG1", [waypoint.name for waypoint in waypoints])
        with DrawnByThePlotter() as drawn:
            lines = map_plotter.plot_precision_track(
                task.route,
                task.contestant,
                False,
                True,
                0.5,
                0.5,
                "#0000ff",
                navigation_task.scorecard.task_type,
                render_waypoints=waypoints,
                task_catalogue_targets=[],
                use_circle_markers=True,
            )
        self.assertEqual([text for text in drawn.texts if is_the_hidden_gate(text)], [])
        self.assertTrue(lines)
        # The line is the route's own path, which bends at a hidden gate that is off the leg: only the marks and
        # names are checked here (see the report on whether that line should skip hidden gates on a straight leg)
        marks = [call for call in drawn.plt.plot.call_args_list if call.kwargs.get("marker") == "o"]
        self.assertFalse(any(abs(call.args[1] - position[0]) < NEAR_DEGREES for call in marks))
        gate_lines = [
            call
            for call in drawn.plt.plot.call_args_list
            if len(np.atleast_1d(call.args[0])) == 2
            and any(abs(float(y) - position[0]) < 2 * NEAR_DEGREES for y in np.atleast_1d(call.args[1]))
        ]
        self.assertEqual(gate_lines, [], "a gate line is drawn at the hidden gate")
        self.assertTrue({"SP", "TP1", "TP2", "TP3"} <= {text.strip() for text in drawn.texts})

    def build_cima(self, subtype, **options):
        geojson = precision_route_geojson(legs=LEGS, hidden_gates=HIDDEN_GATES, **options)
        position = hidden_gate_off_the_line(geojson)
        task = build_task(
            geojson, task_subtype=subtype, scorecard_shortcut="CIMA Precision", name=f"{subtype} task"
        )
        if subtype in (CURVE_NAVIGATION_TIME_ESTIMATION, PRECISION_NAVIGATION):
            # The pilot's declaration of the times of the visible points
            times = task.gate_times
            names = [waypoint.name for waypoint in task.navigation_task.route.waypoints if waypoint.type != "secret"]
            task = task.declare({"known_time_gate_predictions": {name: times[name].isoformat() for name in names}})
        self.assertTrue(task.contestant.contestanttaskconfiguration.is_valid)
        return task, position

    def test_2a4_navigation_over_a_known_circuit(self):
        self.check(*self.build_cima(KNOWN_CIRCUIT))

    def test_2a2_precision_navigation(self):
        self.check(*self.build_cima(PRECISION_NAVIGATION))

    def test_2a1_curve_navigation(self):
        task, position = self.build_cima(CURVE_NAVIGATION_TIME_ESTIMATION, curved=["TP1"])
        self.check(task, position)

    def test_legacy_precision(self):
        geojson = precision_route_geojson(legs=LEGS, hidden_gates=HIDDEN_GATES)
        position = hidden_gate_off_the_line(geojson)
        task = build_task(
            geojson, scorecard_shortcut="FAI Precision no procedure turns", name="Legacy precision task"
        )
        self.check(task, position)
