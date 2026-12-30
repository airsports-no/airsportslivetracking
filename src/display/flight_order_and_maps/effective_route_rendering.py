from __future__ import annotations

"""Shared contestant-aware route reconstruction helpers.

This module is the single sanctioned seam for rebuilding runtime waypoint
objects from compiled contestant/task payloads. Maps, flight orders, and
calculators should all come through here so declaration-aware routes keep one
consistent reconstruction contract.
"""

from typing import Any

from display.utilities.coordinate_utilities import calculate_bearing, calculate_distance_lat_lon
from display.utilities.route_building_utilities import build_waypoint
from display.utilities.task_types import stored_task_type


def _serialised_waypoint_to_runtime_waypoint(item: dict):
    waypoint = build_waypoint(
        item.get("name"),
        item.get("latitude"),
        item.get("longitude"),
        item.get("type"),
        item.get("width", 0.1),
        item.get("time_check", False),
        item.get("gate_check", False),
    )
    waypoint.gate_line = item.get("gate_line") or []
    waypoint.distance_next = item.get("distance_next", -1)
    waypoint.distance_previous = item.get("distance_previous", -1)
    waypoint.bearing_next = item.get("bearing_next", -1)
    waypoint.bearing_from_previous = item.get("bearing_from_previous", -1)
    waypoint.inside_distance = item.get("inside_distance", 0)
    waypoint.outside_distance = item.get("outside_distance", 0)
    waypoint.is_procedure_turn = item.get("is_procedure_turn", False)
    waypoint.is_steep_turn = item.get("is_steep_turn", False)
    waypoint.end_curved = item.get("end_curved", False)
    waypoint.elevation = item.get("elevation", 0)
    return waypoint


def _recompute_leg_geometry(waypoints):
    for index in range(0, len(waypoints) - 1):
        current_waypoint = waypoints[index]
        next_waypoint = waypoints[index + 1]
        current_waypoint.distance_next = calculate_distance_lat_lon(
            (current_waypoint.latitude, current_waypoint.longitude),
            (next_waypoint.latitude, next_waypoint.longitude),
        )
        current_waypoint.bearing_next = calculate_bearing(
            (current_waypoint.latitude, current_waypoint.longitude),
            (next_waypoint.latitude, next_waypoint.longitude),
        )
    for index in range(1, len(waypoints)):
        current_waypoint = waypoints[index]
        previous_waypoint = waypoints[index - 1]
        current_waypoint.distance_previous = calculate_distance_lat_lon(
            (current_waypoint.latitude, current_waypoint.longitude),
            (previous_waypoint.latitude, previous_waypoint.longitude),
        )
        current_waypoint.bearing_from_previous = calculate_bearing(
            (previous_waypoint.latitude, previous_waypoint.longitude),
            (current_waypoint.latitude, current_waypoint.longitude),
        )


def _clone_reference_waypoint(reference_waypoint, name: str):
    clone = type(reference_waypoint)(name)
    clone.latitude = reference_waypoint.latitude
    clone.longitude = reference_waypoint.longitude
    clone.elevation = getattr(reference_waypoint, "elevation", 0)
    clone.gate_line = getattr(reference_waypoint, "gate_line", [])
    clone.width = getattr(reference_waypoint, "width", 0)
    # Compatibility-only placeholder for older payloads that persisted names
    # without full waypoint semantics. Declared catalogue waypoints are gate
    # checks only; only SP/MP/FP are timed in contract navigation.
    clone.time_check = name in {"SP", "MP", "FP"}
    clone.gate_check = True
    clone.type = "tp"
    clone.distance_next = getattr(reference_waypoint, "distance_next", -1)
    clone.distance_previous = getattr(reference_waypoint, "distance_previous", -1)
    clone.bearing_next = getattr(reference_waypoint, "bearing_next", -1)
    clone.bearing_from_previous = getattr(reference_waypoint, "bearing_from_previous", -1)
    clone.end_curved = getattr(reference_waypoint, "end_curved", False)
    return clone


def _build_compat_effective_route_waypoints_from_names(
    route_waypoints, effective_names: list[str], leg_geometry: bool = True
):
    if not effective_names:
        return route_waypoints
    if not route_waypoints:
        return []

    by_name = {item.name: item for item in route_waypoints}
    reference_waypoint = route_waypoints[min(1, len(route_waypoints) - 1)]

    # Compatibility fallback for older compiled payloads that only persisted
    # effective waypoint names. We clone the first interior waypoint geometry so
    # downstream calculators and renderers still receive gate-capable waypoint
    # objects until every declaration-bearing path writes full effective payloads.
    effective_waypoints = []
    for name in effective_names:
        if name in by_name:
            effective_waypoints.append(by_name[name])
        else:
            effective_waypoints.append(_clone_reference_waypoint(reference_waypoint, name))
    if leg_geometry:
        _recompute_leg_geometry(effective_waypoints)
    return effective_waypoints or route_waypoints


def _build_unknown_legs_targets_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    targets = []
    segments = payload.get("segments") or payload.get("unknown_legs_segments") or []
    actual_route = payload.get("actual_route") or payload.get("unknown_legs_actual_route") or {}
    hidden_gates = payload.get("hidden_gates") or payload.get("unknown_legs_hidden_gates") or []

    trigger_names = {
        connector.get("from")
        for connector in actual_route.get("unknown_leg_connectors", [])
        if connector.get("from")
    }

    for segment in segments:
        coordinates_by_name = segment.get("display_coordinates_by_name", {}) or {}
        branch_by_name = {
            branch.get("name"): branch
            for branch in segment.get("dummy_branch_waypoints", [])
            if branch.get("name")
        }
        for waypoint_name in segment.get("display_waypoint_names", []):
            coordinates = coordinates_by_name.get(waypoint_name)
            branch = branch_by_name.get(waypoint_name)
            entry = {
                "name": waypoint_name,
                "coordinates": coordinates,
                "kind": "catalogue_turnpoint",
                "segment_name": segment.get("name"),
            }
            if waypoint_name in trigger_names:
                entry["is_unknown_leg_trigger"] = True
            if branch is not None:
                entry["trigger_point_id"] = branch.get("trigger_point_id")
                entry["branch_sequence"] = branch.get("branch_sequence")
            if isinstance(coordinates, list) and len(coordinates) == 2:
                targets.append(entry)
    for connector in actual_route.get("unknown_leg_connectors", []):
        from_coordinates = connector.get("from_coordinates")
        to_coordinates = connector.get("to_coordinates")
        if isinstance(from_coordinates, list) and len(from_coordinates) == 2:
            targets.append(
                {
                    "name": connector.get("from") or "",
                    "coordinates": from_coordinates,
                    "kind": "unknown_leg_trigger",
                    "trigger_point_id": connector.get("trigger_point_id") or connector.get("from"),
                }
            )
        if isinstance(to_coordinates, list) and len(to_coordinates) == 2:
            targets.append(
                {
                    "name": f"{connector.get('from')}→{connector.get('to')}",
                    "coordinates": to_coordinates,
                    "kind": "unknown_leg_connector_end",
                    "trigger_point_id": connector.get("trigger_point_id") or connector.get("from"),
                    "connector_to_name": connector.get("to"),
                    "segment_name": next(
                        (
                            segment.get("name")
                            for segment in segments
                            if connector.get("to") in (segment.get("display_waypoint_names") or [])
                        ),
                        None,
                    ),
                }
            )
    for gate in hidden_gates:
        coordinates = gate.get("coordinates")
        if isinstance(coordinates, list) and len(coordinates) == 2:
            targets.append(
                {
                    "name": gate.get("name") or "",
                    "coordinates": coordinates,
                    "kind": "hidden_gate",
                }
            )
    return targets


def _attach_curve_controls(targets: list[dict[str, Any]], editable_route) -> list[dict[str, Any]]:
    """
    The route's curved legs for the contestant's view of an unknown-legs route: a point whose incoming leg is curved in
    the route editor gets the curve's control point ("curve_control", [lng, lat]), the point the curve starts from
    ("curve_from") and where that is ("curve_start", [lng, lat]), so the view draws that leg curved. The curve's own
    points are secret waypoints, which that view leaves out, so without this the leg is drawn straight. The start may be
    a hidden gate the view leaves out too: the line then runs to its position before the curve begins.
    """
    def curve(properties: dict, previous: dict | None) -> dict | None:
        control_lat, control_lng = properties.get("controlLat"), properties.get("controlLng")
        if previous is None or properties.get("segmentType") != "curved" or control_lat is None or control_lng is None:
            return None
        return {
            "curve_control": [control_lng, control_lat],
            "curve_from": previous.get("properties", {}).get("name"),
            "curve_start": previous.get("geometry", {}).get("coordinates"),
        }

    route_curves = {}
    feature_by_id = {}
    previous = None
    for feature in editable_route.get_ordered_track_waypoints():
        properties = feature.get("properties", {})
        name = properties.get("name")
        feature_by_id[properties.get("id")] = feature
        if name and (leg := curve(properties, previous)):
            route_curves[name] = leg
        previous = feature

    # A dummy-branch waypoint's leg starts at the previous waypoint on its branch, or at the trigger for the first one
    branch_curves = {}
    branches = {}
    for feature in editable_route.get_features_type("dummy_branch_waypoint"):
        branches.setdefault(feature.get("properties", {}).get("triggerPointId"), []).append(feature)
    for trigger_id, branch in branches.items():
        previous = feature_by_id.get(trigger_id)
        for feature in sorted(branch, key=lambda item: item.get("properties", {}).get("branchSequence") or 0):
            properties = feature.get("properties", {})
            name = properties.get("name")
            if name and (leg := curve(properties, previous)):
                branch_curves[name] = leg
            previous = feature

    for target in targets:
        if target.get("kind") != "catalogue_turnpoint":
            continue
        leg = (branch_curves if target.get("trigger_point_id") else route_curves).get(target.get("name"))
        if leg:
            target.update(leg)
    return targets


def get_task_catalogue_targets(navigation_task, contestant=None) -> list[dict[str, Any]]:
    editable_route = getattr(navigation_task, "editable_route", None)
    if editable_route is None:
        return []

    payload = None
    if contestant is not None:
        config = getattr(contestant, "contestanttaskconfiguration", None)
        if config is not None and config.is_valid:
            candidate = config.compiled_effective_route_payload or {}
            if stored_task_type(navigation_task).has_unknown_legs:
                payload = candidate

    has_unknown_legs = stored_task_type(navigation_task).has_unknown_legs
    if payload and has_unknown_legs:
        return _attach_curve_controls(_build_unknown_legs_targets_from_payload(payload), editable_route)

    compiled_task = getattr(navigation_task, "compilednavigationtask", None)
    compiled_payload = getattr(compiled_task, "compiled_payload", None) if compiled_task is not None else None
    if compiled_payload and has_unknown_legs:
        return _attach_curve_controls(_build_unknown_legs_targets_from_payload(compiled_payload), editable_route)

    targets = []
    for feature in editable_route.get_catalogue_turnpoints():
        properties = feature.get("properties", {})
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        if len(coordinates) != 2:
            continue
        targets.append(
            {
                "name": properties.get("name") or "",
                "coordinates": coordinates,
                "kind": "catalogue_turnpoint",
            }
        )
    circle_feature_groups = [
        (editable_route.get_circle_center_markers(), "circle_center_marker"),
        (editable_route.get_circle_start_markers(), "circle_start_marker"),
        (editable_route.get_circle_entry_markers(), "circle_entry_marker"),
        (editable_route.get_circle_exit_markers(), "circle_exit_marker"),
    ]
    for features, kind in circle_feature_groups:
        for feature in features:
            properties = feature.get("properties", {})
            coordinates = feature.get("geometry", {}).get("coordinates", [])
            if len(coordinates) != 2:
                continue
            targets.append(
                {
                    "name": properties.get("name") or "",
                    "coordinates": coordinates,
                    "kind": kind,
                }
            )
    return targets


def get_hunt_compulsory_point_targets(navigation_task) -> list[dict[str, Any]]:
    """
    The compulsory (timed) points of a turnpoint hunt (2.A6, 2.B2), as targets of kind known_time_gate, for the live
    map. A hunt has no route, so without a pilot's own route these and the catalogue targets are all its map shows.
    Not part of get_task_catalogue_targets, which the flight order and navigation maps draw from as well.
    """
    if not stored_task_type(navigation_task).scores_turnpoint_hunt_targets:
        return []
    editable_route = getattr(navigation_task, "editable_route", None)
    if editable_route is None:
        return []
    targets = []
    for feature in editable_route.get_known_time_gates():
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        if len(coordinates) != 2:
            continue
        targets.append(
            {
                "name": feature.get("properties", {}).get("name") or "",
                "coordinates": coordinates,
                "kind": "known_time_gate",
            }
        )
    return targets


def get_effective_route_waypoints(
    navigation_task, contestant=None, include_contestant_declarations: bool = True, leg_geometry: bool = True
):
    """
    leg_geometry=False skips recomputing the legs' distances and bearings of a names-only (legacy) compiled route - for
    a caller that only asks which gates there are and of what kind: 40 ms for a 162-point route.
    """
    if contestant is not None and include_contestant_declarations:
        config = getattr(contestant, "contestanttaskconfiguration", None)
        if config is not None and config.is_valid:
            payload = config.compiled_effective_route_payload or {}
            effective_waypoints = payload.get("effective_waypoints") or []
            if isinstance(effective_waypoints, list) and effective_waypoints:
                runtime_waypoints = [_serialised_waypoint_to_runtime_waypoint(item) for item in effective_waypoints if isinstance(item, dict)]
                _recompute_leg_geometry(runtime_waypoints)
                return runtime_waypoints
            # Names-only payloads are an older compatibility format; keep the
            # fallback centralized here so every downstream consumer agrees on
            # how that legacy data is rehydrated until the migration is fully
            # retired.
            return _build_compat_effective_route_waypoints_from_names(
                list(navigation_task.route.waypoints),
                contestant.get_effective_waypoint_names(),
                leg_geometry=leg_geometry,
            )
    return list(navigation_task.route.waypoints)
