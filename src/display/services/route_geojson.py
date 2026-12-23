"""GeoJSON of a precision route as the route editor saves it (SP, turn points, finish point, hidden gates).

Moved here from display/calculators/tests/flight_simulator.py so that production code (the tutorial seed data) can build a
route without importing from a test module; flight_simulator re-exports the names.
"""

from typing import Optional, Sequence

from display.utilities.coordinate_utilities import calculate_bearing, project_position_lat_lon


def _route_path_feature(points: Sequence[tuple[float, float]]) -> dict:
    return {
        "type": "Feature",
        "properties": {"featureType": "route_path"},
        "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in points]},
    }


def _route_waypoint_feature(
    sequence: int,
    name: str,
    point_type: str,
    point: tuple[float, float],
    width_m: float,
    timing: bool = True,
    **extra_properties,
) -> dict:
    """A route_waypoint feature with the properties the route editor saves."""
    return {
        "type": "Feature",
        "properties": {
            "id": f"wp-{sequence}",
            "name": name,
            "pointType": point_type,
            "featureType": "route_waypoint",
            "width": width_m,
            "isTiming": timing,
            "isPassing": True,
            "sequence": sequence,
            **extra_properties,
        },
        "geometry": {"type": "Point", "coordinates": [point[1], point[0]]},
    }


def precision_route_geojson(
    start: tuple[float, float] = (60.0, 11.0),
    legs: Sequence[tuple[float, float]] = ((90.0, 6000.0), (160.0, 5000.0), (90.0, 6000.0)),
    width_m: float = 1852.0,
    hidden_gates: Optional[dict[int, Sequence[float]]] = None,
    hidden_timing: bool = False,
    hidden_width_m: float = 300.0,
    untimed: Sequence[str] = (),
    unknown_legs: Optional[dict[str, Sequence[tuple[float, float]]]] = None,
    curved: Sequence[str] = (),
    curve_offset_m: float = 400.0,
) -> dict:
    """A precision-style EditableRoute: SP at `start`, then one waypoint per (bearing, metres) leg.

    Intermediate waypoints are turn points TP1..TPn, the last one is the finish point FP. Features have the shape the
    route editor saves (route_waypoint features with sequence numbers, plus the route_path line).

    `hidden_gates` puts hidden (secret) gates HG1, HG2, ... on the legs, in route order: it maps the number of a leg
    (0 is SP to TP1) to the fractions of that leg's length at which the gates lie. Hidden gates are not time gates
    unless `hidden_timing` is set. They are `hidden_width_m` wide: a narrow gate can be missed without a sharp turn.
    The waypoints named in `untimed` are not time gates. `unknown_legs` turns the named turn points into unknown-leg
    points (2.A5) and gives each its extension waypoints EXT1, EXT2, ...: (bearing, metres) steps from the point. The
    extension waypoints are not on the route, which is flown along the backbone. The legs that end at the waypoints named
    in `curved` are curved (2.A1 needs one): their control point lies `curve_offset_m` to the right of the middle of the
    leg.
    """
    points = [start]
    for bearing, distance in legs:
        points.append(project_position_lat_lon(points[-1], bearing, distance))
    waypoints = []  # (name, point type, point, timing, width)
    hidden_count = 0
    for index, point in enumerate(points):
        name, point_type = ("SP", "sp") if index == 0 else (f"TP{index}", "tp")
        if index == len(points) - 1:
            name, point_type = "FP", "fp"
        if name in (unknown_legs or {}):
            point_type = "ul"
        waypoints.append((name, point_type, point, name not in untimed, width_m))
        for fraction in sorted((hidden_gates or {}).get(index, ())):
            if index == len(points) - 1:
                raise ValueError("The finish point starts no leg")
            hidden_count += 1
            bearing, distance = legs[index]
            hidden_point = project_position_lat_lon(point, bearing, distance * fraction)
            waypoints.append((f"HG{hidden_count}", "secret", hidden_point, hidden_timing, hidden_width_m))
    features = [_route_path_feature([waypoint[2] for waypoint in waypoints])]
    extension_count = 0
    for sequence, (name, point_type, point, timing, width) in enumerate(waypoints):
        extra = {"unknownLegHeading": 90.0} if point_type == "ul" else {}
        if name in curved:
            if sequence == 0:
                raise ValueError("The start point ends no leg")
            previous_point = waypoints[sequence - 1][2]
            middle = ((previous_point[0] + point[0]) / 2, (previous_point[1] + point[1]) / 2)
            leg_bearing = calculate_bearing(previous_point, point)
            control = project_position_lat_lon(middle, (leg_bearing + 90.0) % 360.0, curve_offset_m)
            extra = {"segmentType": "curved", "controlLat": control[0], "controlLng": control[1]}
        features.append(_route_waypoint_feature(sequence, name, point_type, point, width, timing, **extra))
        previous = point
        for branch, (bearing, distance) in enumerate((unknown_legs or {}).get(name, ())):
            previous = project_position_lat_lon(previous, bearing, distance)
            extension_count += 1
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "id": f"ext-{extension_count}",
                        "name": f"EXT{extension_count}",
                        "featureType": "dummy_branch_waypoint",
                        "triggerPointId": f"wp-{sequence}",
                        "branchSequence": branch,
                    },
                    "geometry": {"type": "Point", "coordinates": [previous[1], previous[0]]},
                }
            )
    return {"type": "FeatureCollection", "features": features}


def catalogue_turnpoint_feature(name: str, point: tuple[float, float], score_value: Optional[float] = None) -> dict:
    """A free catalogue turn point (2.A3, 2.A6, 2.B2), optionally with its score value."""
    properties = {"id": f"cat-{name}", "name": name, "pointType": "tp", "featureType": "catalogue_turnpoint"}
    if score_value is not None:
        properties["scoreValue"] = score_value
    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {"type": "Point", "coordinates": [point[1], point[0]]},
    }


def contract_route_from_points(
    sp: tuple[float, float],
    mp: tuple[float, float],
    fp: tuple[float, float],
    catalogue: Sequence[tuple[float, float]],
    width_m: float = 1852.0,
) -> dict:
    """A 2.A3 route as the route editor saves it: SP, MP and FP (lat, lon) and the free catalogue turn points, named TP 1, TP 2 ..
    in the order given (as the editor names them)."""
    backbone = [("SP", "sp", sp), ("MP", "tp", mp), ("FP", "fp", fp)]
    features = [_route_path_feature([point for _, _, point in backbone])]
    for sequence, (name, point_type, point) in enumerate(backbone):
        features.append(_route_waypoint_feature(sequence, name, point_type, point, width_m))
    for number, point in enumerate(catalogue, start=1):
        features.append(catalogue_turnpoint_feature(f"TP {number}", point))
    return {"type": "FeatureCollection", "features": features}
