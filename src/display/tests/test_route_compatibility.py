from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from display.models import EditableRoute
from display.services.route_compatibility import (
    LEGACY_COMPILER_PRIMITIVE_KEYS,
    extract_route_primitives,
    get_blocking_reasons,
    get_compatible_task_subtypes,
)
from display.services.route_compatibility import (
    no_compatible_routes_message as _no_compatible_routes_message,
)
from display.services.task_templates import no_compatible_task_types_message as _no_compatible_task_types_message
from display.services.task_templates import task_template_choices as _task_template_choices
from display.utilities.task_types import (
    ANR_CATALOGUE,
    CIRCLE,
    CONTRACT_NAVIGATION_TIME_CONTROLS,
    DURATION,
    KNOWN_CIRCUIT,
    LEGACY_AIRSPORTS,
    LEGACY_ANR_CORRIDOR,
    LEGACY_LANDING,
    LEGACY_PRECISION,
    LIMITED_FUEL_TURNPOINT_HUNT,
    PRECISION_NAVIGATION,
)
from display.utilities.task_types import ANR_CORRIDOR, PRECISION

TRACK_FEATURE = {
    "type": "Feature",
    "properties": {"featureType": "route_path"},
    "geometry": {"type": "LineString", "coordinates": [[11.0, 60.0], [11.1, 60.1]]},
}


def waypoint_feature(point_type: str, name: str = "TP") -> dict:
    return {
        "type": "Feature",
        "properties": {
            "id": f"{name}-1",
            "name": name,
            "pointType": point_type,
            "featureType": "route_waypoint",
            "width": 1852,
            "isTiming": True,
            "isPassing": True,
            "sequence": 0,
        },
        "geometry": {"type": "Point", "coordinates": [11.0, 60.0]},
    }


def landing_gate_feature() -> dict:
    return {
        "type": "Feature",
        "properties": {"id": "ldg-1", "name": "LDG", "featureType": "landing_gate"},
        "geometry": {"type": "LineString", "coordinates": [[11.0, 60.0], [11.0, 60.001]]},
    }


class TestRouteCompatibilityRuleset(TestCase):
    def test_route_with_track_is_compatible_with_all_backbone_legacy_families(self):
        route = EditableRoute.objects.create(
            name="Track route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
        )
        compatible = get_compatible_task_subtypes(route)
        for subtype in (LEGACY_PRECISION, LEGACY_ANR_CORRIDOR, LEGACY_AIRSPORTS):
            self.assertIn(subtype, compatible)

    def test_route_without_track_is_incompatible_with_backbone_legacy_families(self):
        route = EditableRoute.objects.create(name="Empty route", route={"type": "FeatureCollection", "features": []})
        compatible = get_compatible_task_subtypes(route)
        for subtype in (LEGACY_PRECISION, LEGACY_ANR_CORRIDOR, LEGACY_AIRSPORTS):
            self.assertNotIn(subtype, compatible)
        reasons = get_blocking_reasons(extract_route_primitives(route), LEGACY_PRECISION)
        self.assertIn(
            "The route needs a route line. Use the Route waypoint tool to place the waypoints; the line is drawn "
            "between them.",
            reasons,
        )

    def test_dummy_waypoint_blocks_corridor_task_types_but_not_plain_precision(self):
        route = EditableRoute.objects.create(
            name="Dummy branch route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("dummy")]},
        )
        compatible = get_compatible_task_subtypes(route)
        self.assertIn(LEGACY_PRECISION, compatible)
        self.assertNotIn(LEGACY_ANR_CORRIDOR, compatible)
        self.assertNotIn(LEGACY_AIRSPORTS, compatible)
        reasons = get_blocking_reasons(extract_route_primitives(route), LEGACY_ANR_CORRIDOR)
        self.assertIn("Not allowed in this task type: Dummy waypoints.", reasons)

    def test_landing_requires_landing_gate(self):
        route_without_gate = EditableRoute.objects.create(
            name="No landing gate", route={"type": "FeatureCollection", "features": [TRACK_FEATURE]}
        )
        self.assertNotIn(LEGACY_LANDING, get_compatible_task_subtypes(route_without_gate))

        route_with_gate = EditableRoute.objects.create(
            name="Landing gate",
            route={"type": "FeatureCollection", "features": [landing_gate_feature()]},
        )
        self.assertIn(LEGACY_LANDING, get_compatible_task_subtypes(route_with_gate))

    def test_anr_catalogue_does_not_require_auxiliary_paths(self):
        # route_to_sp_path/route_from_fp_path are optional auxiliary compliance features that
        # most authored routes never have - a plain route with just a track is compatible.
        route = EditableRoute.objects.create(
            name="Plain ANR route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
        )
        self.assertEqual(get_blocking_reasons(extract_route_primitives(route), ANR_CATALOGUE), [])
        self.assertIn(ANR_CATALOGUE, get_compatible_task_subtypes(route))

    def test_route_waypoint_required_for_backbone_task_types_but_not_no_backbone_ones(self):
        # A track with no route_waypoint Point features (e.g. authored purely for a no-backbone
        # subtype like circle) must not satisfy any task type that needs an actual backbone.
        route = EditableRoute.objects.create(
            name="Track only, no waypoints",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE]},
        )
        compatible = get_compatible_task_subtypes(route)
        for subtype in (
            LEGACY_PRECISION,
            LEGACY_ANR_CORRIDOR,
            LEGACY_AIRSPORTS,
            PRECISION_NAVIGATION,
            KNOWN_CIRCUIT,
            ANR_CATALOGUE,
        ):
            self.assertNotIn(subtype, compatible)

    def test_hidden_gate_is_required_by_precision_navigation_and_counts_as_evidence_for_a_known_circuit(self):
        # Hidden gates are optional on the other task types; 2.A2 is scored on them, so it needs one. A known circuit
        # needs a timed turn point (its known time gates), a hidden gate or a photo, so a route with only SP, FP and an
        # untimed turn point is not one.
        route = EditableRoute.objects.create(
            name="Plain precision route",
            route={
                "type": "FeatureCollection",
                "features": [
                    TRACK_FEATURE,
                    {**waypoint_feature("sp", "SP"), "properties": {**waypoint_feature("sp", "SP")["properties"], "sequence": 0}},
                    {
                        **waypoint_feature("tp", "TP1"),
                        "properties": {**waypoint_feature("tp", "TP1")["properties"], "sequence": 1, "isTiming": False},
                    },
                    {**waypoint_feature("fp", "FP"), "properties": {**waypoint_feature("fp", "FP")["properties"], "sequence": 2}},
                ],
            },
        )
        self.assertEqual(
            get_blocking_reasons(extract_route_primitives(route), KNOWN_CIRCUIT),
            [
                "A known circuit needs at least one timed turn point, hidden gate or photo: without one there is "
                "nothing to score besides the start and finish."
            ],
        )
        self.assertNotIn(KNOWN_CIRCUIT, get_compatible_task_subtypes(route))
        self.assertNotIn(PRECISION_NAVIGATION, get_compatible_task_subtypes(route))
        self.assertEqual(
            ["Precision navigation needs at least one hidden gate: the task is scored on them."],
            get_blocking_reasons(extract_route_primitives(route), PRECISION_NAVIGATION),
        )
        # A timed turn point is enough for a known circuit, but not for precision navigation.
        route.route["features"][2]["properties"]["isTiming"] = True
        self.assertEqual(get_blocking_reasons(extract_route_primitives(route), KNOWN_CIRCUIT), [])
        self.assertIn(KNOWN_CIRCUIT, get_compatible_task_subtypes(route))
        self.assertNotIn(PRECISION_NAVIGATION, get_compatible_task_subtypes(route))
        route.route["features"][2]["properties"]["isTiming"] = False
        hidden_gate = waypoint_feature("secret", "HG1")
        hidden_gate["properties"]["sequence"] = 3
        route.route["features"].append(hidden_gate)
        self.assertEqual(get_blocking_reasons(extract_route_primitives(route), KNOWN_CIRCUIT), [])
        self.assertIn(KNOWN_CIRCUIT, get_compatible_task_subtypes(route))

    def test_circle_requires_all_four_markers(self):
        route = EditableRoute.objects.create(
            name="Partial circle",
            route={
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"id": "cm-1", "name": "CM", "featureType": "circle_center_marker"},
                        "geometry": {"type": "Point", "coordinates": [11.2, 60.2]},
                    }
                ],
            },
        )
        reasons = get_blocking_reasons(extract_route_primitives(route), CIRCLE)
        self.assertIn("Missing from the route: Circle start marker (SP).", reasons)
        self.assertIn("Missing from the route: Circle entry marker (X).", reasons)
        self.assertIn("Missing from the route: Circle exit marker (WP).", reasons)
        self.assertNotIn(CIRCLE, get_compatible_task_subtypes(route))

    def test_turnpoint_hunt_structural_rules_apply_to_the_canonical_compatibility_set(self):
        # get_blocking_reasons alone only checks primitive presence - turnpoint_hunt_structural_
        # errors (no route backbone, exactly three known_time_gate markers) must also be reflected
        # in get_compatible_task_subtypes itself (the route editor compatibility API, persisted
        # EditableRoute.compatible_task_types, and the task-template picker all consult this), not
        # just the separate pre-creation API check.
        def turnpoint_hunt_route(*, with_backbone: bool, known_time_gate_count: int) -> EditableRoute:
            features = []
            if with_backbone:
                features.append(TRACK_FEATURE)
            features.append(
                {
                    "type": "Feature",
                    "properties": {"id": "ctp-1", "name": "CTP1", "featureType": "catalogue_turnpoint"},
                    "geometry": {"type": "Point", "coordinates": [11.0, 60.0]},
                }
            )
            for index in range(known_time_gate_count):
                features.append(
                    {
                        "type": "Feature",
                        "properties": {"id": f"ktg-{index}", "name": f"KTG{index}", "featureType": "known_time_gate"},
                        "geometry": {"type": "Point", "coordinates": [11.1 + index * 0.1, 60.1 + index * 0.1]},
                    }
                )
            return EditableRoute.objects.create(
                name=f"Turnpoint hunt backbone={with_backbone} gates={known_time_gate_count}",
                route={"type": "FeatureCollection", "features": features},
            )

        route_with_backbone = turnpoint_hunt_route(with_backbone=True, known_time_gate_count=3)
        self.assertNotIn(LIMITED_FUEL_TURNPOINT_HUNT, get_compatible_task_subtypes(route_with_backbone))

        route_with_wrong_gate_count = turnpoint_hunt_route(with_backbone=False, known_time_gate_count=1)
        self.assertNotIn(LIMITED_FUEL_TURNPOINT_HUNT, get_compatible_task_subtypes(route_with_wrong_gate_count))

        valid_route = turnpoint_hunt_route(with_backbone=False, known_time_gate_count=3)
        self.assertIn(LIMITED_FUEL_TURNPOINT_HUNT, get_compatible_task_subtypes(valid_route))

    def test_turnpoint_hunt_is_not_blocked_by_the_route_editor_canvas_default_empty_track(self):
        # Regression test: the route editor's canvas includes an empty route_path feature (a
        # LineString with zero coordinates) by default, even for a route built entirely from the
        # 2.A6 Turnpoint hunt wizard template, which never asks the user to draw a track at all.
        # EditableRoute.get_track() used to treat that vestigial feature the same as a real,
        # drawn backbone, so turnpoint_hunt_structural_errors' "no route backbone" check
        # permanently rejected every route ever authored in the editor for this subtype - even
        # ones with exactly the right primitives and genuinely no drawn track.
        empty_track_feature = {
            "type": "Feature",
            "properties": {"featureType": "route_path"},
            "geometry": {"type": "LineString", "coordinates": []},
        }
        features = [
            empty_track_feature,
            {
                "type": "Feature",
                "properties": {"id": "ctp-1", "name": "TP 1", "featureType": "catalogue_turnpoint"},
                "geometry": {"type": "Point", "coordinates": [11.0, 60.0]},
            },
        ]
        for index in range(3):
            features.append(
                {
                    "type": "Feature",
                    "properties": {"id": f"ktg-{index}", "name": f"CP{index + 1}", "featureType": "known_time_gate"},
                    "geometry": {"type": "Point", "coordinates": [11.1 + index * 0.1, 60.1 + index * 0.1]},
                }
            )
        route = EditableRoute.objects.create(
            name="Turnpoint hunt with vestigial empty route_path",
            route={"type": "FeatureCollection", "features": features},
        )

        self.assertIsNone(route.get_track())
        compatible = get_compatible_task_subtypes(route)
        self.assertIn(LIMITED_FUEL_TURNPOINT_HUNT, compatible)

    def test_contract_navigation_structural_rules_apply_to_the_canonical_compatibility_set(self):
        # A route satisfying required_primitives alone (a track, one route waypoint, one
        # catalogue turnpoint) is not necessarily a valid contract-navigation route -
        # contract_navigation_structural_errors' exactly-three-waypoints-as-SP/MP/FP rule must also
        # be reflected here, not just in TaskCompiler's post-creation compile-time check, or a route
        # like this could be offered/accepted at task-creation time only to permanently fail every
        # contestant's declaration compile once the task exists.
        def contract_navigation_route(*, waypoint_specs: list[tuple[str, str]]) -> EditableRoute:
            features = [TRACK_FEATURE]
            for sequence, (point_type, name) in enumerate(waypoint_specs):
                feature = waypoint_feature(point_type, name)
                feature["properties"]["sequence"] = sequence
                features.append(feature)
            features.append(
                {
                    "type": "Feature",
                    "properties": {"id": "ctp-1", "name": "CTP1", "featureType": "catalogue_turnpoint"},
                    "geometry": {"type": "Point", "coordinates": [11.5, 60.5]},
                }
            )
            return EditableRoute.objects.create(
                name=f"Contract navigation waypoints={waypoint_specs}",
                route={"type": "FeatureCollection", "features": features},
            )

        route_with_extra_waypoint = contract_navigation_route(
            waypoint_specs=[("sp", "SP"), ("tp", "WP 2"), ("tp", "WP 3"), ("secret", "WP 4"), ("fp", "FP")]
        )
        self.assertNotIn(CONTRACT_NAVIGATION_TIME_CONTROLS, get_compatible_task_subtypes(route_with_extra_waypoint))
        reasons = get_blocking_reasons(
            extract_route_primitives(route_with_extra_waypoint), CONTRACT_NAVIGATION_TIME_CONTROLS, route_with_extra_waypoint
        )
        self.assertIn("Contract navigation requires exactly three route waypoints: SP, MP, and FP.", reasons)

        valid_route = contract_navigation_route(waypoint_specs=[("sp", "SP"), ("tp", "MP"), ("fp", "FP")])
        self.assertIn(CONTRACT_NAVIGATION_TIME_CONTROLS, get_compatible_task_subtypes(valid_route))

    def test_unsaved_route_with_no_features_key_returns_no_primitives(self):
        # Model default for `route` is an empty list, not {"features": []} - must not crash.
        route = EditableRoute(name="Brand new, unsaved")
        self.assertEqual(extract_route_primitives(route), {})
        # DURATION (2.B3) needs a landing area, so a route with no content at all suits no task type.
        self.assertEqual(get_compatible_task_subtypes(route), [])

    def test_duration_does_not_require_takeoff_or_landing_gate(self):
        # calculator_factory.py always adds SpeedInferredTakeoffLandingCalculator for DURATION
        # tasks, a fallback source of takeoff/landing events for routes with no authored gates.
        # The landing area is what the task needs.
        landing_area = {
            "type": "Feature",
            "properties": {
                "id": "area-1",
                "name": "Landing area",
                "featureType": "zone",
                "polygonType": "duration_landing_area",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[11.0, 60.0], [11.1, 60.0], [11.1, 60.1], [11.0, 60.0]]],
            },
        }
        route = EditableRoute.objects.create(
            name="No gates", route={"type": "FeatureCollection", "features": [TRACK_FEATURE, landing_area]}
        )
        self.assertIn(DURATION, get_compatible_task_subtypes(route))
        route_without_area = EditableRoute.objects.create(
            name="No gates, no area", route={"type": "FeatureCollection", "features": [TRACK_FEATURE]}
        )
        self.assertNotIn(DURATION, get_compatible_task_subtypes(route_without_area))


class TestTaskTemplateChoicesRouteFiltering(TestCase):
    def test_no_route_leaves_choices_unfiltered(self):
        choices = _task_template_choices(user=None, editable_route=None)
        legacy_keys = dict(dict(choices).get("Legacy", ()))
        self.assertIn(PRECISION, legacy_keys)
        self.assertIn(ANR_CORRIDOR, legacy_keys)

    def test_incompatible_route_hard_filters_out_task_types(self):
        route = EditableRoute.objects.create(
            name="Dummy branch route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("dummy")]},
        )
        choices = _task_template_choices(user=None, editable_route=route)
        legacy_keys = dict(dict(choices).get("Legacy", ()))
        self.assertIn(PRECISION, legacy_keys)
        self.assertNotIn(ANR_CORRIDOR, legacy_keys)

    def test_empty_route_yields_no_legacy_choices(self):
        route = EditableRoute.objects.create(name="Empty", route={"type": "FeatureCollection", "features": []})
        choices = _task_template_choices(user=None, editable_route=route)
        groups = dict(choices)
        self.assertNotIn("Legacy", groups)


class TestNoCompatibleTaskTypesMessage(TestCase):
    def setUp(self):
        # can_user_see_task_subtype treats user=None as unrestricted ("no user context"), so
        # exercising the gated-out case requires a real, ungranted, non-superuser account.
        self.user = get_user_model().objects.create(email="no-compatible-types@example.com")

    @override_settings(GATE_CIMA_TASK_VISIBILITY=True, DEFAULT_FREE_TASK_TYPE_GROUPS=["legacy"])
    def test_message_names_closest_match_when_nothing_is_compatible(self):
        # Gating CIMA visibility out is what keeps the candidates to the legacy families, none of which an
        # empty route suits.
        route = EditableRoute.objects.create(name="Empty", route={"type": "FeatureCollection", "features": []})
        message = _no_compatible_task_types_message(self.user, route)
        self.assertIsNotNone(message)
        self.assertIn("closest match", message)

    def test_message_is_none_when_route_has_no_blocking_reasons(self):
        # A plain precision route suits the legacy precision family, so there's nothing to explain.
        route = EditableRoute.objects.create(
            name="Plain precision route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
        )
        self.assertIsNone(_no_compatible_task_types_message(self.user, route))

    @override_settings(GATE_CIMA_TASK_VISIBILITY=True, DEFAULT_FREE_TASK_TYPE_GROUPS=["legacy"])
    def test_message_is_present_when_no_templates_are_compatible(self):
        # Mirrors what the task_templates API endpoint (editableroutes-task-templates) does when
        # its choices list comes back empty - previously exercised via the now-removed
        # ContestSelectForm, which just wired these same two functions together.
        route = EditableRoute.objects.create(name="Empty", route={"type": "FeatureCollection", "features": []})
        self.assertEqual(_task_template_choices(self.user, editable_route=route), [])
        self.assertIsNotNone(_no_compatible_task_types_message(self.user, route))

    def test_no_message_when_templates_are_compatible(self):
        route = EditableRoute.objects.create(
            name="Plain precision route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
        )
        self.assertTrue(_task_template_choices(self.user, editable_route=route))
        self.assertIsNone(_no_compatible_task_types_message(self.user, route))


class TestNoCompatibleRoutesMessage(TestCase):
    def test_message_lists_required_and_forbidden_primitives(self):
        message = _no_compatible_routes_message(CIRCLE)
        self.assertIn("circle_center_marker", message)
        self.assertIn("circle_start_marker", message)

    def test_message_lists_forbidden_primitives_for_anr_corridor(self):
        message = _no_compatible_routes_message(LEGACY_ANR_CORRIDOR)
        self.assertIn("must not have", message)
        self.assertIn("dummy_waypoint", message)


class TestTaskCompilerPrimitivesContractUnchanged(TestCase):
    def test_build_compiled_primitives_keys_match_historical_contract(self):
        route = EditableRoute.objects.create(
            name="Contract check",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
        )
        primitives = extract_route_primitives(route)
        subset = {key: primitives[key] for key in LEGACY_COMPILER_PRIMITIVE_KEYS}
        self.assertEqual(set(subset.keys()), set(LEGACY_COMPILER_PRIMITIVE_KEYS))
        # route_path/route_waypoint/takeoff_gate/landing_gate are ruleset-only additions and must
        # not leak into the persisted compiled_primitives contract.
        self.assertNotIn("route_path", subset)
        self.assertNotIn("route_waypoint", subset)
        self.assertNotIn("takeoff_gate", subset)
        self.assertNotIn("landing_gate", subset)


class TestDeclaredTaskTypes(TestCase):
    """EditableRoute.intended_task_types is what the author chose, as stored."""

    def make_route(self, intended):
        route = EditableRoute.objects.create(
            name="Declared route",
            route={"type": "FeatureCollection", "features": [TRACK_FEATURE, waypoint_feature("tp")]},
            intended_task_types=intended,
        )
        self.assertGreater(len(route.compatible_task_types), 1)
        return route

    def test_an_explicit_declaration_of_every_compatible_type_survives_a_save_and_read(self):
        route = self.make_route([])
        route.intended_task_types = list(reversed(route.compatible_task_types))
        route.save()

        route = EditableRoute.objects.get(pk=route.pk)
        self.assertEqual(set(route.compatible_task_types), set(route.intended_task_types))
        self.assertGreater(len(route.intended_task_types), 1)

    def test_the_migration_clears_a_prefilled_intent_only(self):
        import importlib

        from django.apps import apps

        clear = importlib.import_module("display.migrations.0220_clear_prefilled_intended_task_types")
        prefilled = self.make_route([])
        EditableRoute.objects.filter(pk=prefilled.pk).update(
            intended_task_types=list(reversed(prefilled.compatible_task_types))
        )
        subset = self.make_route([])
        EditableRoute.objects.filter(pk=subset.pk).update(intended_task_types=subset.compatible_task_types[:2])
        single = self.make_route([])
        EditableRoute.objects.filter(pk=single.pk).update(
            intended_task_types=single.compatible_task_types[:1], compatible_task_types=single.compatible_task_types[:1]
        )

        clear.clear_prefilled_intent(apps, None)

        self.assertEqual([], EditableRoute.objects.get(pk=prefilled.pk).intended_task_types)
        self.assertEqual(subset.compatible_task_types[:2], EditableRoute.objects.get(pk=subset.pk).intended_task_types)
        self.assertEqual(single.compatible_task_types[:1], EditableRoute.objects.get(pk=single.pk).intended_task_types)

    def test_a_real_subset_is_kept(self):
        route = self.make_route([])
        subset = route.compatible_task_types[:2]
        route.intended_task_types = subset
        route.save()

        self.assertEqual(subset, EditableRoute.objects.get(pk=route.pk).intended_task_types)

    def test_a_single_type_equal_to_the_only_compatible_type_is_kept(self):
        route = EditableRoute.objects.create(name="Empty route", route={"type": "FeatureCollection", "features": []})
        only = route.compatible_task_types[:1]
        route.compatible_task_types = only
        route.intended_task_types = only

        self.assertEqual(only, route.intended_task_types)

    def test_intent_that_the_route_does_not_meet_yet_is_kept(self):
        route = self.make_route([PRECISION_NAVIGATION])

        self.assertNotIn(PRECISION_NAVIGATION, route.compatible_task_types)
        self.assertEqual([PRECISION_NAVIGATION], route.intended_task_types)

    def test_infer_follows_only_a_satisfied_template(self):
        from display.services.route_compatibility import infer_intended_task_subtypes

        route = self.make_route([])

        self.assertEqual([], infer_intended_task_subtypes(route))
        self.assertEqual([], infer_intended_task_subtypes(route, PRECISION_NAVIGATION))
        self.assertEqual([LEGACY_PRECISION], infer_intended_task_subtypes(route, LEGACY_PRECISION))
