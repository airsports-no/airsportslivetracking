"""2.A5 as segments connected by unknown legs: an unknown-leg point may have no extension (the pilot leaves a segment at its
very end), and one unknown leg may follow another (a chained unknown-leg point lies on no drawn segment, needs no extension
and is on the contestants' map in no form). Checked on the compiled task, the requirements, the map the contestants get,
the photos and a simulated flight along the true route, which is scored as a perfect flight should be."""

from copy import deepcopy

from django.test import TestCase

from display.calculators.tests.cima_scenario_support import CimaScenarioCase
from display.calculators.tests.flight_simulator import build_task
from display.flight_order_and_maps import map_plotter
from display.flight_order_and_maps.effective_route_rendering import get_task_catalogue_targets
from display.models import EditableRoute
from display.services.photo_management import get_navigation_task_photo_targets, get_unknown_leg_photo_names
from display.services.route_compatibility import (
    evaluate_route_requirements,
    extract_route_primitives,
    get_blocking_reasons,
    get_compatible_task_subtypes,
    get_route_warnings,
)
from display.services.route_geojson import precision_route_geojson
from display.tests.test_hidden_gates_on_navigation_maps import DrawnByThePlotter, lines_pass_near
from display.utilities.coordinate_utilities import calculate_bearing
from display.utilities.task_types import UNKNOWN_LEGS, get_task_type

LEGS = ((90.0, 6000.0), (150.0, 5000.0), (100.0, 6000.0), (90.0, 5000.0))


def chained_route_geojson(**options) -> dict:
    """SP, TP1 (unknown-leg point with an extension), TP2 (a chained unknown-leg point: no extension), TP3, FP."""
    return precision_route_geojson(legs=LEGS, unknown_legs={"TP1": [(90.0, 3000.0)], "TP2": []}, **options)


def position_of(geojson: dict, name: str) -> tuple[float, float]:
    feature = next(item for item in geojson["features"] if item["properties"].get("name") == name)
    longitude, latitude = feature["geometry"]["coordinates"]
    return latitude, longitude


def route_of(geojson: dict) -> EditableRoute:
    return EditableRoute(name="Unknown legs", route=geojson)


class RequirementsOfConnectedSegmentsTest(TestCase):
    def reasons(self, geojson):
        route = route_of(geojson)
        return get_blocking_reasons(extract_route_primitives(route), UNKNOWN_LEGS, route)

    def test_a_point_at_the_end_of_its_segment_needs_no_extension(self):
        geojson = precision_route_geojson(unknown_legs={"TP1": []})
        self.assertEqual([], self.reasons(geojson))
        self.assertIn(UNKNOWN_LEGS, get_compatible_task_subtypes(route_of(geojson)))
        self.assertEqual([], get_route_warnings(route_of(geojson)))

    def test_a_chained_point_needs_no_extension_and_is_counted(self):
        route = route_of(chained_route_geojson())
        self.assertEqual([], self.reasons(chained_route_geojson()))
        results = {item.key: item for item in evaluate_route_requirements(extract_route_primitives(route), get_task_type(UNKNOWN_LEGS), route)}
        self.assertEqual(1, results["chained_unknown_leg"].found)
        self.assertTrue(results["chained_unknown_leg"].satisfied)
        self.assertEqual(2, results["unknown_leg"].found)
        self.assertEqual([], get_route_warnings(route))

    def test_a_route_without_a_chained_point_has_none(self):
        route = route_of(precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)]}))
        results = {item.key: item for item in evaluate_route_requirements(extract_route_primitives(route), get_task_type(UNKNOWN_LEGS), route)}
        self.assertEqual(0, results["chained_unknown_leg"].found)

    def test_a_hidden_gate_between_two_unknown_leg_points_does_not_make_the_second_one_a_first(self):
        geojson = precision_route_geojson(
            legs=LEGS, unknown_legs={"TP1": [(90.0, 3000.0)], "TP2": []}, hidden_gates={1: (0.5,)}
        )
        route = route_of(geojson)
        results = {item.key: item for item in evaluate_route_requirements(extract_route_primitives(route), get_task_type(UNKNOWN_LEGS), route)}
        self.assertEqual(1, results["chained_unknown_leg"].found)

    def test_the_half_built_route_is_not_compatible_until_the_segments_are_connected(self):
        geojson = precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)]})
        half_built = deepcopy(geojson)
        for feature in half_built["features"]:
            if feature["properties"].get("name") == "TP2":
                feature["properties"]["startsNewSegment"] = True
        self.assertEqual([], self.reasons(geojson))
        self.assertNotIn(UNKNOWN_LEGS, get_compatible_task_subtypes(route_of(half_built)))
        (reason,) = self.reasons(half_built)
        self.assertIn("connected to the next by an unknown leg", reason)

    def test_a_half_built_route_is_stored_and_read_back_without_loss(self):
        geojson = precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)]})
        for feature in geojson["features"]:
            if feature["properties"].get("name") == "TP2":
                feature["properties"]["startsNewSegment"] = True
        route = EditableRoute.objects.create(name="Half built", route=geojson)
        route.refresh_from_db()
        marked = [item["properties"]["name"] for item in route.get_ordered_track_waypoints() if item["properties"].get("startsNewSegment")]
        self.assertEqual(["TP2"], marked)


class CompiledChainedPointTest(CimaScenarioCase):
    task_subtype = UNKNOWN_LEGS

    def setUp(self):
        self.geojson = chained_route_geojson()
        self.task = build_task(
            self.geojson, task_subtype=UNKNOWN_LEGS, scorecard_shortcut="CIMA Precision", whole_second_gate_times=True
        )

    def payload(self):
        return self.task.navigation_task.compilednavigationtask.compiled_payload

    def test_the_task_is_valid(self):
        self.assertTrue(self.task.contestant.contestanttaskconfiguration.is_valid)
        self.assertEqual([], self.payload()["validation_errors"])

    def test_the_chained_point_starts_no_segment_and_is_in_none(self):
        segments = self.payload()["unknown_legs_segments"]
        self.assertEqual([["SP", "TP1", "EXT1"], ["TP3", "FP"]], [segment["display_waypoint_names"] for segment in segments])
        for segment in segments:
            self.assertNotIn("TP2", segment["actual_waypoint_names"])
            self.assertNotIn("TP2", segment["display_coordinates_by_name"])

    def test_the_true_route_goes_through_it_and_its_unknown_legs_are_connectors(self):
        actual = self.payload()["unknown_legs_actual_route"]
        self.assertEqual(["SP", "TP1", "TP2", "TP3", "FP"], actual["waypoint_names"])
        self.assertEqual([("TP1", "TP2"), ("TP2", "TP3")], [(item["from"], item["to"]) for item in actual["unknown_leg_connectors"]])
        chained = actual["unknown_leg_connectors"][1]
        self.assertEqual([], chained["dummy_branch_waypoints"])

    def test_the_contestants_map_shows_the_two_segments_and_nothing_of_the_chained_point(self):
        targets = get_task_catalogue_targets(self.task.navigation_task, contestant=self.task.contestant)
        shown = {target["name"] for target in targets if target["kind"] == "catalogue_turnpoint"}
        self.assertEqual({"SP", "TP1", "EXT1", "TP3", "FP"}, shown)
        position = position_of(self.geojson, "TP2")
        with DrawnByThePlotter() as drawn:
            lines = map_plotter.plot_unknown_legs_segments(self.task.route, self.task.contestant, targets, False, True, 0.5, "#0000ff")
            map_plotter.plot_catalogue_targets(targets, "#0000ff")
        self.assertEqual(2, len(lines))
        self.assertFalse(lines_pass_near(lines, position))
        self.assertFalse(drawn.draws_near(position))
        self.assertNotIn("TP2", [text.strip() for text in drawn.texts])
        self.assertNotIn("Unknown leg", " ".join(drawn.texts))

    def test_each_unknown_leg_point_has_a_photo_and_its_own_course(self):
        self.assertEqual({"TP1", "TP2"}, get_unknown_leg_photo_names(self.task.navigation_task))
        photo_targets = {item["name"]: item["target_kind"] for item in get_navigation_task_photo_targets(self.task.navigation_task)}
        self.assertEqual("unknown_leg", photo_targets["TP1"])
        self.assertEqual("unknown_leg", photo_targets["TP2"])
        waypoints = {waypoint.name: waypoint for waypoint in self.task.route.waypoints}
        self.assertEqual("ul", waypoints["TP2"].type)
        # The course printed on a photo is the bearing of the leg that leaves the point: to the second point, then to TP3
        self.assertAlmostEqual(
            calculate_bearing(position_of(self.geojson, "TP1"), position_of(self.geojson, "TP2")), waypoints["TP1"].bearing_next, delta=0.5
        )
        self.assertAlmostEqual(
            calculate_bearing(position_of(self.geojson, "TP2"), position_of(self.geojson, "TP3")), waypoints["TP2"].bearing_next, delta=0.5
        )

    def test_a_perfect_flight_along_the_true_route_is_perfect(self):
        names = [waypoint.name for waypoint in self.task.effective_waypoints]
        self.assertEqual(["SP", "TP1", "TP2", "TP3", "FP"], names)
        self.fly_reference_pilot()
        track = self.task.generate_track([])
        result = self.task.run(track)
        self.assertEqual([], result.missed_gates)
        self.assertEqual([], [message for message in result.messages if message.score])
        self.assertEqual([], result.messages_of_type("backtracking"))
        self.assert_final_score(result, 1000, "perfect flight through two unknown legs in a row")


class CompiledPointAtTheEndOfASegmentTest(CimaScenarioCase):
    """The pilot leaves the first segment at its very end: the unknown-leg point has no extension."""

    task_subtype = UNKNOWN_LEGS

    def setUp(self):
        self.geojson = precision_route_geojson(unknown_legs={"TP1": []})
        self.task = build_task(
            self.geojson, task_subtype=UNKNOWN_LEGS, scorecard_shortcut="CIMA Precision", whole_second_gate_times=True
        )

    def test_the_segment_ends_at_the_point_and_the_next_one_starts_after_it(self):
        payload = self.task.navigation_task.compilednavigationtask.compiled_payload
        self.assertEqual([], payload["validation_errors"])
        segments = payload["unknown_legs_segments"]
        self.assertEqual([["SP", "TP1"], ["TP2", "FP"]], [segment["display_waypoint_names"] for segment in segments])
        self.assertEqual([[]], [segment["dummy_branch_waypoints"] for segment in segments[:1]])
        (connector,) = payload["unknown_legs_actual_route"]["unknown_leg_connectors"]
        self.assertEqual(("TP1", "TP2", []), (connector["from"], connector["to"], connector["dummy_branch_waypoint_names"]))

    def test_the_contestants_map_draws_the_segment_to_the_end_without_marking_the_point(self):
        targets = get_task_catalogue_targets(self.task.navigation_task, contestant=self.task.contestant)
        position = position_of(self.geojson, "TP1")
        with DrawnByThePlotter() as drawn:
            lines = map_plotter.plot_unknown_legs_segments(self.task.route, self.task.contestant, targets, False, True, 0.5, "#0000ff")
            map_plotter.plot_catalogue_targets(targets, "#0000ff")
        self.assertEqual(2, len(lines))
        self.assertTrue(lines_pass_near(lines, position))
        self.assertNotIn("TP1", [text.strip() for text in drawn.texts])
        marker_calls = [call for call in drawn.plt.plot.call_args_list if call.kwargs.get("marker") == "o"]
        for call in marker_calls:
            self.assertFalse(abs(call.args[1] - position[0]) < 1e-6 and abs(call.args[0] - position[1]) < 1e-6)

    def test_the_point_has_its_photo_and_a_perfect_flight_is_perfect(self):
        self.assertEqual({"TP1"}, get_unknown_leg_photo_names(self.task.navigation_task))
        self.fly_reference_pilot()
        result = self.task.run(self.task.generate_track([]))
        self.assertEqual([], result.missed_gates)
        self.assert_final_score(result, 1000, "perfect flight with the unknown-leg point at the end of a segment")
