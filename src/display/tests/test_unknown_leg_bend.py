"""The bend of the line the contestants see at an unknown-leg point of a 2.A5 route, and an unknown-leg point on a curve.

The first half is about the warning (display.services.unknown_leg_bend): the line arriving at the point against the line
leaving it towards the first extension waypoint, as tangents for curved legs. The second half builds a route the way the
route editor does when the unknown-leg point is placed on a curved leg (the curve split in two exactly, the part after the
point becoming the extension leg) and checks what the backend makes of it: the true route the contestant is scored on and
the line the contestant sees.
"""

import json
import math
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient

from display.calculators.tests.cima_scenario_support import CimaScenarioCase
from display.calculators.tests.flight_simulator import (
    _route_path_feature,
    _route_waypoint_feature,
    build_task,
    precision_route_geojson,
)
from display.flight_order_and_maps.effective_route_rendering import get_task_catalogue_targets
from display.models import EditableRoute
from display.services.route_compatibility import extract_route_primitives, get_blocking_reasons, get_route_warnings
from display.services.unknown_leg_bend import (
    UNKNOWN_LEG_BEND_TOLERANCE_DEGREES,
    inbound_bearing,
    outbound_bearing,
    unknown_leg_bend_message,
    unknown_leg_bends,
)
from display.utilities.coordinate_utilities import bearing_difference, calculate_bearing
from display.utilities.task_types import UNKNOWN_LEGS


def lerp(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def unknown_leg_on_curve_route_geojson(
    parameter: float = 0.6, extension_curved: bool = True, curve_offset_m: float = 600.0
):
    """SP, an unknown-leg point TP1 on a curve, TP2 and FP, with the extension waypoint EXT1 where the curve ends.

    What the route editor builds when the unknown-leg point is placed on a curved leg from SP to a waypoint: the curve is
    split at the point exactly (de Casteljau, in latitude and longitude as the curves are drawn), the first part ends at
    the unknown-leg point and the second part is the curved leg to the extension waypoint. The waypoint the curve ended at
    has left the true route, which goes on from the unknown-leg point to TP2. With `extension_curved` False the extension
    leg is the straight line to EXT1 instead (it meets the first part at an angle).
    """
    base = precision_route_geojson(curved=["TP1"], curve_offset_m=curve_offset_m)
    waypoints = {
        item["properties"]["name"]: item
        for item in base["features"]
        if item["properties"].get("featureType") == "route_waypoint"
    }

    def lat_lon(feature):
        return feature["geometry"]["coordinates"][1], feature["geometry"]["coordinates"][0]

    start, end, third, finish = (lat_lon(waypoints[name]) for name in ("SP", "TP1", "TP2", "FP"))
    control = (waypoints["TP1"]["properties"]["controlLat"], waypoints["TP1"]["properties"]["controlLng"])
    first_control = lerp(start, control, parameter)
    second_control = lerp(control, end, parameter)
    middle = lerp(first_control, second_control, parameter)

    features = [
        _route_path_feature([start, middle, third, finish]),
        _route_waypoint_feature(0, "SP", "sp", start, 1852.0, True),
        _route_waypoint_feature(
            1,
            "TP1",
            "ul",
            middle,
            1852.0,
            True,
            segmentType="curved",
            controlLat=first_control[0],
            controlLng=first_control[1],
            unknownLegHeading=90.0,
        ),
        _route_waypoint_feature(2, "TP2", "tp", third, 1852.0, True),
        _route_waypoint_feature(3, "FP", "fp", finish, 1852.0, True),
    ]
    extension = {
        "type": "Feature",
        "properties": {
            "id": "ext-1",
            "name": "EXT1",
            "pointType": "dummy",
            "featureType": "dummy_branch_waypoint",
            "width": 1852.0,
            "isTiming": False,
            "isPassing": True,
            "triggerPointId": "wp-1",
            "branchSequence": 0,
        },
        "geometry": {"type": "Point", "coordinates": [end[1], end[0]]},
    }
    if extension_curved:
        extension["properties"].update(
            {"segmentType": "curved", "controlLat": second_control[0], "controlLng": second_control[1]}
        )
    features.append(extension)
    return {"type": "FeatureCollection", "features": features}


def route_of(geojson: dict) -> EditableRoute:
    return EditableRoute(name="Unknown legs", route=geojson)


class BendOfAStraightLegTest(TestCase):
    """The extension of an unknown-leg point whose inbound leg is straight: SP to TP1 flies east (bearing 90)."""

    def bends(self, *extension_legs):
        return unknown_leg_bends(route_of(precision_route_geojson(unknown_legs={"TP1": list(extension_legs)})))

    def test_an_extension_that_continues_the_leg_does_not_bend(self):
        self.assertEqual([], self.bends((90.0, 3000.0)))

    def test_only_the_first_extension_waypoint_decides(self):
        # The legs after the first are the organiser's own business: the point is where the first leg starts
        self.assertEqual([], self.bends((90.0, 3000.0), (30.0, 2000.0)))

    def test_a_bend_of_the_tutorial_route_is_found(self):
        (bend,) = self.bends((125.0, 3000.0))
        self.assertEqual("TP1", bend.point_name)
        self.assertAlmostEqual(35.0, bend.bend_degrees, delta=0.3)
        self.assertEqual("right", bend.direction)

    def test_the_direction_of_the_bend_is_the_way_the_line_turns(self):
        (bend,) = self.bends((60.0, 3000.0))
        self.assertAlmostEqual(30.0, bend.bend_degrees, delta=0.3)
        self.assertEqual("left", bend.direction)

    def test_a_bend_within_the_tolerance_counts_as_straight_and_one_beyond_it_does_not(self):
        inside = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES - 0.5
        beyond = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES + 0.5
        self.assertEqual([], self.bends((90.0 + inside, 3000.0)))
        self.assertEqual([], self.bends((90.0 - inside, 3000.0)))
        self.assertEqual(1, len(self.bends((90.0 + beyond, 3000.0))))
        self.assertEqual(1, len(self.bends((90.0 - beyond, 3000.0))))

    def test_a_point_without_an_extension_has_nothing_to_compare(self):
        self.assertEqual([], unknown_leg_bends(route_of(precision_route_geojson(unknown_legs={"TP1": []}))))

    def test_a_null_branch_sequence_counts_as_zero(self):
        geojson = precision_route_geojson(unknown_legs={"TP1": [(125.0, 3000.0), (90.0, 2000.0)]})
        for feature in geojson["features"]:
            if feature["properties"].get("featureType") == "dummy_branch_waypoint":
                feature["properties"]["branchSequence"] = None
        # Both sort as zero, in the order they come: the first one decides, as before
        (bend,) = unknown_leg_bends(route_of(geojson))
        self.assertEqual("TP1", bend.point_name)

    def test_a_chained_point_has_no_bend_even_with_extension_waypoints_on_it(self):
        # TP2 follows the unknown-leg point TP1, so it lies on no drawn segment: its extension (bearing 125, where the
        # leg from TP1 flies 160) is not a bend. TP1, whose extension continues SP to TP1, has none either.
        route = route_of(precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)], "TP2": [(125.0, 3000.0)]}))
        self.assertEqual([], unknown_leg_bends(route))

    def test_a_route_without_unknown_legs_has_no_bends(self):
        self.assertEqual([], unknown_leg_bends(route_of(precision_route_geojson())))
        self.assertEqual([], unknown_leg_bends(None))
        self.assertEqual([], unknown_leg_bends(EditableRoute()))

    def test_the_message_says_what_is_wrong_why_it_matters_and_what_to_do(self):
        message = unknown_leg_bend_message("TP1", 35.2)
        self.assertIn('turns 35 degrees at the unknown-leg point "TP1"', message)
        self.assertIn("so contestants can see where it is", message)
        self.assertIn("Choose a place where the segment runs straight on or curves smoothly.", message)
        self.assertNotIn("extension", message)

    def test_the_warning_is_reported_with_the_route_and_is_not_a_failed_requirement(self):
        route = route_of(precision_route_geojson(unknown_legs={"TP1": [(125.0, 3000.0)]}))
        (warning,) = get_route_warnings(route)
        self.assertEqual("unknown_leg_bend", warning.key)
        self.assertEqual(("TP1",), warning.points)
        self.assertEqual(unknown_leg_bend_message("TP1", warning_degrees(warning)), warning.message)
        # The route is still valid for the task
        self.assertEqual([], get_blocking_reasons(extract_route_primitives(route), UNKNOWN_LEGS, route))
        self.assertEqual(
            [], get_route_warnings(route_of(precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)]})))
        )


def warning_degrees(warning) -> float:
    return float(warning.message.split("turns ")[1].split(" degrees")[0])


class BendOfACurvedLegTest(TestCase):
    """The line the contestants see is a curve: its tangent at the point counts, not the chord."""

    def test_a_curve_continued_by_its_own_second_part_does_not_bend(self):
        for parameter in (0.3, 0.6, 0.85):
            with self.subTest(parameter=parameter):
                self.assertEqual([], unknown_leg_bends(route_of(unknown_leg_on_curve_route_geojson(parameter))))

    def test_a_curve_met_by_a_straight_extension_to_the_same_point_bends(self):
        route = route_of(unknown_leg_on_curve_route_geojson(0.6, extension_curved=False))
        (bend,) = unknown_leg_bends(route)
        self.assertEqual("TP1", bend.point_name)
        self.assertGreater(bend.bend_degrees, UNKNOWN_LEG_BEND_TOLERANCE_DEGREES)

    def test_the_directions_are_those_of_the_tangents_not_the_chords(self):
        geojson = unknown_leg_on_curve_route_geojson(0.6)
        waypoints = route_of(geojson).get_ordered_track_waypoints()
        extension = next(item for item in geojson["features"] if item["properties"].get("name") == "EXT1")
        inbound = inbound_bearing(waypoints[0], waypoints[1])
        outbound = outbound_bearing(waypoints[1], extension)
        self.assertAlmostEqual(0.0, bearing_difference(inbound, outbound), delta=0.01)
        chord = calculate_bearing(
            (waypoints[0]["geometry"]["coordinates"][1], waypoints[0]["geometry"]["coordinates"][0]),
            (waypoints[1]["geometry"]["coordinates"][1], waypoints[1]["geometry"]["coordinates"][0]),
        )
        # The curve bends away to the right of the chord (the control point is 600 m to the right of the middle)
        self.assertGreater(abs(bearing_difference(chord, inbound)), 5.0)

    def test_a_straight_extension_along_the_tangent_does_not_bend_but_along_the_chord_does(self):
        geojson = precision_route_geojson(curved=["TP1"], unknown_legs={"TP2": [(90.0, 3000.0)]}, curve_offset_m=600.0)
        route = route_of(geojson)
        waypoints = route.get_ordered_track_waypoints()
        tp2_name_bearing = calculate_bearing(
            (waypoints[1]["geometry"]["coordinates"][1], waypoints[1]["geometry"]["coordinates"][0]),
            (waypoints[2]["geometry"]["coordinates"][1], waypoints[2]["geometry"]["coordinates"][0]),
        )
        # TP2 is straight from TP1 (bearing 160): an extension going 90 bends by 70 degrees, one going 160 does not
        (bend,) = unknown_leg_bends(route)
        self.assertAlmostEqual(abs(bearing_difference(tp2_name_bearing, 90.0)), bend.bend_degrees, delta=0.5)
        straight_on = precision_route_geojson(
            curved=["TP1"], unknown_legs={"TP2": [(tp2_name_bearing, 3000.0)]}, curve_offset_m=600.0
        )
        self.assertEqual([], unknown_leg_bends(route_of(straight_on)))


class ToleranceSharedWithTheRouteEditorTest(TestCase):
    FIXTURE_LOCATIONS = (
        Path(__file__).resolve().parents[3] / "react_vite/src/features/route-editor/unknownLegBend.json",
        Path("/workspace/react_vite/src/features/route-editor/unknownLegBend.json"),
    )

    def test_the_tolerance_is_the_one_the_route_editor_reads(self):
        fixture = next((path for path in self.FIXTURE_LOCATIONS if path.exists()), None)
        if fixture is None:
            self.skipTest("react_vite/ is not visible from this environment")
        self.assertEqual(UNKNOWN_LEG_BEND_TOLERANCE_DEGREES, json.loads(fixture.read_text())["toleranceDegrees"])

    def test_the_tolerance_is_small(self):
        self.assertTrue(1.0 <= UNKNOWN_LEG_BEND_TOLERANCE_DEGREES <= 3.0)


class TaskCompatibilityApiWarningsTest(TestCase):
    def setUp(self):
        user = get_user_model().objects.create(email="unknown-leg-bend-api@example.com")
        user.user_permissions.add(Permission.objects.get(codename="add_editableroute"))
        self.client = APIClient()
        self.client.force_authenticate(user)

    def post(self, geojson: dict) -> dict:
        response = self.client.post("/api/v1/editableroutes/task_compatibility/", {"route": geojson}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_a_bend_is_a_warning_and_the_route_stays_compatible(self):
        payload = self.post(precision_route_geojson(unknown_legs={"TP1": [(125.0, 3000.0)]}))
        self.assertIn(UNKNOWN_LEGS, payload["compatible_task_types"])
        (warning,) = payload["warnings"]
        self.assertEqual("unknown_leg_bend", warning["key"])
        self.assertEqual(["TP1"], warning["points"])
        self.assertIn("so contestants can see where it is", warning["message"])
        unknown_legs = next(entry for entry in payload["subtypes"] if entry["key"] == UNKNOWN_LEGS)
        self.assertTrue(unknown_legs["compatible"])
        self.assertEqual([], unknown_legs["missing_reasons"])

    def test_a_straight_continuation_has_no_warning(self):
        self.assertEqual([], self.post(precision_route_geojson(unknown_legs={"TP1": [(90.0, 3000.0)]}))["warnings"])


class UnknownLegOnACurveRouteTest(CimaScenarioCase):
    """The unknown-leg point sits on the curve; the true route turns at it onto the leg to TP2."""

    task_subtype = UNKNOWN_LEGS

    def setUp(self):
        self.geojson = unknown_leg_on_curve_route_geojson(0.6)
        self.task = build_task(
            self.geojson,
            task_subtype=UNKNOWN_LEGS,
            scorecard_shortcut="CIMA Precision",
            whole_second_gate_times=True,
        )

    def test_the_route_is_valid_for_the_task_and_has_no_bend(self):
        self.assertTrue(self.task.contestant.contestanttaskconfiguration.is_valid)
        self.assertEqual(
            [],
            get_blocking_reasons(
                extract_route_primitives(self.task.editable_route), UNKNOWN_LEGS, self.task.editable_route
            ),
        )
        self.assertEqual([], get_route_warnings(self.task.editable_route))

    def test_the_curve_is_built_up_to_the_unknown_leg_point_only(self):
        names = [waypoint.name for waypoint in self.task.route.waypoints]
        real = [name for name in names if not name.startswith("Curve ")]
        self.assertEqual(["SP", "TP1", "TP2", "FP"], real)
        # 19 generated points on the curve before the unknown-leg point, none after it (the true leg to TP2 is straight)
        self.assertEqual(
            ["Curve 1.%d" % number for number in range(1, 20)], [n for n in names if n.startswith("Curve ")]
        )
        self.assertEqual("TP1", names[names.index("Curve 1.19") + 1])
        waypoint = next(item for item in self.task.route.waypoints if item.name == "TP1")
        self.assertEqual("ul", waypoint.type)

    def test_the_gate_of_the_unknown_leg_point_is_square_to_the_curve_where_it_arrives(self):
        waypoints = {waypoint.name: waypoint for waypoint in self.task.route.waypoints}
        gate = waypoints["TP1"].gate_line
        gate_bearing = calculate_bearing((gate[0][0], gate[0][1]), (gate[1][0], gate[1][1]))
        route = self.task.editable_route
        ordered = route.get_ordered_track_waypoints()
        tangent = inbound_bearing(ordered[0], ordered[1])
        off_square = abs(abs(bearing_difference(gate_bearing, tangent)) - 90.0)
        self.assertLess(off_square, 3.0)

    def test_the_contestant_is_scored_along_the_true_route_and_a_perfect_flight_is_perfect(self):
        names = [waypoint.name for waypoint in self.task.effective_waypoints if not waypoint.name.startswith("Curve ")]
        self.assertEqual(["SP", "TP1", "TP2", "FP"], names)
        self.fly_reference_pilot()
        track = self.task.generate_track([])
        result = self.task.run(track)
        self.assertEqual([], result.missed_gates)
        self.assertEqual([], [message for message in result.messages if message.score])
        self.assertEqual([], result.messages_of_type("backtracking"))
        self.assert_final_score(result, 1000, "perfect flight along the true route")

    def test_the_contestants_see_the_curve_through_the_point_and_on_to_the_extension(self):
        targets = get_task_catalogue_targets(self.task.navigation_task, self.task.contestant)
        by_name = {target["name"]: target for target in targets if target["kind"] == "catalogue_turnpoint"}
        self.assertEqual({"SP", "TP1", "EXT1"}, {name for name in by_name if name in ("SP", "TP1", "EXT1")})
        trigger_properties = next(
            item["properties"] for item in self.geojson["features"] if item["properties"].get("name") == "TP1"
        )
        extension_properties = next(
            item["properties"] for item in self.geojson["features"] if item["properties"].get("name") == "EXT1"
        )
        # The leg into the unknown-leg point is drawn as the curve of the editor, from SP
        self.assertEqual("SP", by_name["TP1"]["curve_from"])
        self.assertEqual(
            [trigger_properties["controlLng"], trigger_properties["controlLat"]], by_name["TP1"]["curve_control"]
        )
        # and the extension leg as the curve that continues it, from the unknown-leg point
        self.assertEqual("TP1", by_name["EXT1"]["curve_from"])
        self.assertEqual(
            [extension_properties["controlLng"], extension_properties["controlLat"]], by_name["EXT1"]["curve_control"]
        )
        self.assertEqual(
            next(item for item in self.geojson["features"] if item["properties"].get("name") == "TP1")["geometry"][
                "coordinates"
            ],
            by_name["EXT1"]["curve_start"],
        )

    def test_the_compiled_payload_lists_the_waypoints_each_view_gets(self):
        payload = self.task.navigation_task.compilednavigationtask.compiled_payload
        first, second = payload["unknown_legs_segments"]
        # The contestants' line: SP, the unknown-leg point and its extension; then the part after the point
        self.assertEqual(["SP", "TP1", "EXT1"], first["display_waypoint_names"])
        self.assertEqual(["TP2", "FP"], second["display_waypoint_names"])
        # The true route: the unknown-leg point is on it and the extension is not
        self.assertEqual(["SP", "TP1", "TP2", "FP"], payload["unknown_legs_actual_route"]["waypoint_names"])
        (connector,) = payload["unknown_legs_actual_route"]["unknown_leg_connectors"]
        self.assertEqual(("TP1", "TP2"), (connector["from"], connector["to"]))
        self.assertEqual(["EXT1"], connector["dummy_branch_waypoint_names"])


class UnknownLegPointOnACurveWithAStraightExtensionTest(TestCase):
    def test_the_route_builds_and_the_bend_is_found(self):
        geojson = unknown_leg_on_curve_route_geojson(0.5, extension_curved=False)
        task = build_task(geojson, task_subtype=UNKNOWN_LEGS, scorecard_shortcut="CIMA Precision")
        self.assertTrue(task.contestant.contestanttaskconfiguration.is_valid)
        self.assertEqual(1, len(get_route_warnings(task.editable_route)))
        self.assertTrue(math.isfinite(unknown_leg_bends(task.editable_route)[0].bend_degrees))
