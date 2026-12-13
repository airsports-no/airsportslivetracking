"""Synthetic flight simulator and scoring runner for backend scoring tests.

Three parts, each usable on its own:

1. Track generation (now in display.services.synthetic_flight, re-exported here). `generate_track` turns the contestant's effective waypoints and gate times into 1 Hz positions that
   follow the legs and cross every gate at its expected time, with a lead-in before the first gate and a lead-out after
   the last one. Small, composable `Deviation` objects (time offset, missed gate, skipped gate, orbit, reversal, double
   crossing, ...) change the flight; `circle_flight` builds the 2.A7 circle manoeuvre.
2. Task building. `build_task` creates a task the way the wizard does (EditableRoute -> Route -> NavigationTask ->
   Contestant -> ContestantTaskCompiler); `precision_route_geojson` gives a simple route to fly.
3. Scoring. `run_flight` feeds positions through the real calculators (`calculator_factory`, live_processing=False) and
   applies every emitted score message with the real `ContestantProcessor.update_score_from_thread`, so the result
   holds both the messages and the final score. A task of the quality scoring model (CIMA 2.A1-2.B3) is applied
   with its side effects, as in production: the score log holds the raw contributions, and the task score P of every
   contestant is derived from them by display.services.task_scoring (`ScoringResult.score` is P as the database holds it
   now, so it also changes when a later flight of another contestant of the task moves Qmax; `raw_quality` is Q).

Geometry is done in a local metric frame (east x, north y) from a `Projector`; positive lateral offsets are to the
right of the direction of flight. Samples are taken half a second off the whole-second grid by default so that no
sample lies exactly on a gate line (gate times are whole seconds), which would make the crossing ambiguous.
"""

import datetime
import uuid
from dataclasses import dataclass, field, replace
from queue import Queue
from types import SimpleNamespace
from typing import Callable, Iterable, Optional, Sequence
from unittest.mock import patch

from display.calculators.calculator_factory import calculator_factory
from display.calculators.calculator_output import LiveCalculatorOutput
from display.calculators.contestant_processor import ContestantProcessor, ScoreAccumulator
from display.calculators.gate_calculator import GateCalculator
from display.calculators.update_score_message import UpdateScoreMessage
from display.utilities.coordinate_utilities import Projector, calculate_bearing, project_position_lat_lon

from display.services.synthetic_flight import (  # noqa: F401 - the names flight_simulator has always exported
    KNOT_IN_MS,
    NAUTICAL_MILE_IN_M,
    UTC,
    AltitudeProfile,
    AltitudeSegment,
    Deviation,
    DoubleCrossing,
    Knot,
    LateralOffset,
    MissGate,
    Orbit,
    Plan,
    ProcedureTurn,
    Reverse,
    SidewaysExcursion,
    SimPosition,
    SkipGate,
    TimeOffset,
    VisitOrder,
    WrongDirectionCrossing,
    _altitude_function,
    _bearing_deg,
    _point_on_leg,
    _right,
    _signed_bearing_change,
    _unit,
    _xy_to_lat_lon,
    build_plan,
    circle_flight,
    duration_flight,
    generate_track,
    sample_plan,
)



# ---------------------------------------------------------------------------------------------------------------------
# Measuring a generated track
# ---------------------------------------------------------------------------------------------------------------------


def gate_line_xy(
    waypoints: Sequence, index: int, half_width_m: float, projector: Projector
) -> tuple[tuple[float, float], tuple[float, float]]:
    """A gate line through waypoint `index`, perpendicular to the bisector of the legs, `half_width_m` each side.

    This is an independent re-derivation for checking the generated track, not the calculators' own gate line.
    """
    projected = [projector.project_point(w.latitude, w.longitude) for w in waypoints]
    directions = []
    if index > 0:
        directions.append(
            _unit(
                projected[index].projected_x - projected[index - 1].projected_x,
                projected[index].projected_y - projected[index - 1].projected_y,
            )
        )
    if index < len(waypoints) - 1:
        directions.append(
            _unit(
                projected[index + 1].projected_x - projected[index].projected_x,
                projected[index + 1].projected_y - projected[index].projected_y,
            )
        )
    forward = _unit(sum(d[0] for d in directions), sum(d[1] for d in directions))
    right = _right(forward)
    centre = (projected[index].projected_x, projected[index].projected_y)
    return (
        (centre[0] - right[0] * half_width_m, centre[1] - right[1] * half_width_m),
        (centre[0] + right[0] * half_width_m, centre[1] + right[1] * half_width_m),
    )


def line_crossings(
    positions: Sequence[SimPosition],
    line: tuple[tuple[float, float], tuple[float, float]],
    projector: Projector,
) -> list[tuple[datetime.datetime, int]]:
    """Where consecutive positions cross the finite `line` (metric frame): (interpolated time, direction).

    With a line from `gate_line_xy`, +1 means crossing in the direction of the route and -1 against it.
    """
    (x1, y1), (x2, y2) = line
    lx, ly = x2 - x1, y2 - y1

    def side(point):
        return lx * (point[1] - y1) - ly * (point[0] - x1)

    def xy(position):
        projected = projector.project_point(position.latitude, position.longitude)
        return projected.projected_x, projected.projected_y

    crossings = []
    previous = xy(positions[0])
    for before, after in zip(positions, positions[1:]):
        current = xy(after)
        side_before, side_after = side(previous), side(current)
        if side_before * side_after < 0:
            fraction = side_before / (side_before - side_after)
            point = (
                previous[0] + fraction * (current[0] - previous[0]),
                previous[1] + fraction * (current[1] - previous[1]),
            )
            along = ((point[0] - x1) * lx + (point[1] - y1) * ly) / (lx * lx + ly * ly)
            if 0.0 <= along <= 1.0:
                time = before.time + (after.time - before.time) * fraction
                crossings.append((time, 1 if side_after > 0 else -1))
        previous = current
    return crossings


@dataclass(frozen=True)
class Crossing:
    """One crossing of a gate line: when, in which direction (+1 along the route, -1 against it) and how many seconds
    after the gate's expected time (None for a gate without one)."""

    time: datetime.datetime
    direction: int
    error_s: Optional[float]


def gate_crossings(
    waypoints: Sequence,
    gate_times: dict,
    positions: Sequence[SimPosition],
    projector: Projector,
    gates: Optional[Iterable[str]] = None,
) -> dict[str, list[Crossing]]:
    """Where a track crosses the gate lines of `waypoints`, found from the geometry alone (independent of the
    calculators). Returns, per gate name, its crossings in time order; a gate never crossed has an empty list.
    The gate line is `gate_line_xy` through the waypoint, as wide as the waypoint says (`width` in nautical miles)."""
    wanted = set(gates) if gates is not None else None
    result: dict[str, list[Crossing]] = {}
    for index, waypoint_ in enumerate(waypoints):
        name = waypoint_.name
        if (wanted is not None and name not in wanted) or name not in gate_times:
            continue
        half_width = float(getattr(waypoint_, "width", 1.0) or 1.0) * NAUTICAL_MILE_IN_M / 2.0
        line = gate_line_xy(waypoints, index, half_width, projector)
        expected = gate_times.get(name)
        result[name] = [
            Crossing(time, direction, (time - expected).total_seconds() if expected else None)
            for time, direction in sorted(line_crossings(positions, line, projector))
        ]
    return result


# ---------------------------------------------------------------------------------------------------------------------
# Building a task the way the wizard does
# ---------------------------------------------------------------------------------------------------------------------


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


def curve_with_hidden_gates_route_geojson(
    parameters: Sequence[float] = (0.3, 0.7),
    hidden_timing: bool = False,
    hidden_width_m: float = 300.0,
    curve_offset_m: float = 400.0,
    **route_options,
) -> dict:
    """`precision_route_geojson` with TP1 curved, and hidden gates HG1, HG2, ... on the curve of the first leg.

    The gates are put on the curve the way the route editor does when a hidden gate is placed on a curved leg: each is a
    secret waypoint ending a curved segment, with the control point of the first half of the curve it splits, and the
    point after it keeps the second half (a de Casteljau split in latitude and longitude, which draws exactly the old
    curve). `parameters` are the curve parameters of the gates, in increasing order.
    """
    route = precision_route_geojson(
        curved=["TP1"], curve_offset_m=curve_offset_m, hidden_timing=hidden_timing, **route_options
    )
    waypoints = sorted(
        (item for item in route["features"] if item["properties"].get("featureType") == "route_waypoint"),
        key=lambda item: item["properties"]["sequence"],
    )
    start, end = waypoints[0], waypoints[1]
    assert end["properties"]["name"] == "TP1"

    def lat_lon(feature):
        return feature["geometry"]["coordinates"][1], feature["geometry"]["coordinates"][0]

    def lerp(a, b, t):
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    gates = []
    segment_start = lat_lon(start)
    control = (end["properties"]["controlLat"], end["properties"]["controlLng"])
    end_point = lat_lon(end)
    done = 0.0
    for number, parameter in enumerate(parameters, start=1):
        t = (parameter - done) / (1.0 - done)
        first_control = lerp(segment_start, control, t)
        second_control = lerp(control, end_point, t)
        middle = lerp(first_control, second_control, t)
        gates.append(
            _route_waypoint_feature(
                0,
                f"HG{number}",
                "secret",
                middle,
                hidden_width_m,
                hidden_timing,
                segmentType="curved",
                controlLat=first_control[0],
                controlLng=first_control[1],
            )
        )
        segment_start, control, done = middle, second_control, parameter
    end["properties"]["controlLat"], end["properties"]["controlLng"] = control
    ordered = [waypoints[0], *gates, *waypoints[1:]]
    new_ids = {}
    for sequence, feature in enumerate(ordered):
        if feature in waypoints:  # the gates have no id of an earlier numbering
            new_ids[feature["properties"]["id"]] = f"wp-{sequence}"
        feature["properties"]["sequence"] = sequence
        feature["properties"]["id"] = f"wp-{sequence}"
    others = [item for item in route["features"] if item not in waypoints]
    # The extensions of unknown legs refer to the waypoint they leave from
    for item in others:
        trigger = item["properties"].get("triggerPointId")
        if trigger in new_ids:
            item["properties"]["triggerPointId"] = new_ids[trigger]
    return {"type": "FeatureCollection", "features": [*others, *ordered]}


def local_point(origin: tuple[float, float], along_m: float, across_m: float = 0.0) -> tuple[float, float]:
    """(lat, lon) `along_m` metres east of `origin` and `across_m` metres south of it (negative: north)."""
    point = project_position_lat_lon(origin, 90.0, along_m)
    return project_position_lat_lon(point, 180.0, across_m) if across_m else point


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


def known_time_gate_feature(name: str, point: tuple[float, float], width_m: float = 1852.0) -> dict:
    """A standalone timed turn point (the compulsory gates of 2.A6 and 2.B2)."""
    return {
        "type": "Feature",
        "properties": {
            "id": f"ktg-{name}",
            "name": name,
            "pointType": "tp",
            "featureType": "known_time_gate",
            "width": width_m,
        },
        "geometry": {"type": "Point", "coordinates": [point[1], point[0]]},
    }


def contract_route_geojson(
    start: tuple[float, float] = (60.0, 11.0),
    mp_along_m: float = 9260.0,
    fp_along_m: float = 18520.0,
    catalogue: Optional[dict[str, tuple[float, float]]] = None,
    width_m: float = 1852.0,
) -> dict:
    """A 2.A3 route: SP, MP and FP on a line east from `start` (the backbone) and the free catalogue turn points,
    each given as (metres east of SP, metres south of the line)."""
    backbone = [
        ("SP", "sp", start),
        ("MP", "tp", local_point(start, mp_along_m)),
        ("FP", "fp", local_point(start, fp_along_m)),
    ]
    features = [_route_path_feature([point for _, _, point in backbone])]
    for sequence, (name, point_type, point) in enumerate(backbone):
        features.append(_route_waypoint_feature(sequence, name, point_type, point, width_m))
    for name, (along, across) in (catalogue or {}).items():
        features.append(catalogue_turnpoint_feature(name, local_point(start, along, across)))
    return {"type": "FeatureCollection", "features": features}


def hunt_route_geojson(
    start: tuple[float, float] = (60.0, 11.0),
    compulsory: Optional[dict[str, tuple[float, float]]] = None,
    catalogue: Optional[dict[str, tuple[float, float, Optional[float]]]] = None,
    width_m: float = 1852.0,
) -> dict:
    """A 2.A6 / 2.B2 route: no backbone, three standalone timed turn points (`compulsory`: name -> (metres east of
    `start`, metres south)) and free catalogue points (`catalogue`: name -> (east, south, score value))."""
    features = [
        known_time_gate_feature(name, local_point(start, along, across), width_m)
        for name, (along, across) in (compulsory or {}).items()
    ]
    for name, (along, across, value) in (catalogue or {}).items():
        features.append(catalogue_turnpoint_feature(name, local_point(start, along, across), value))
    return {"type": "FeatureCollection", "features": features}


def circle_marker_feature(feature_type: str, name: str, point: tuple[float, float], width_m: float = 1852.0) -> dict:
    """A 2.A7 circle marker. `feature_type` is circle_start_marker, circle_entry_marker, circle_center_marker or
    circle_exit_marker; the point type is derived from it as the route editor does."""
    point_type = feature_type.removesuffix("_marker").replace("circle_", "circle_")
    return {
        "type": "Feature",
        "properties": {
            "id": f"{point_type}-{name}",
            "name": name,
            "pointType": point_type,
            "featureType": feature_type,
            "width": width_m,
        },
        "geometry": {"type": "Point", "coordinates": [point[1], point[0]]},
    }


def circle_route_geojson(
    centre: tuple[float, float],
    start_m: tuple[float, float] = (-1000.0, 0.0),
    entry_m: tuple[float, float] = (500.0, 0.0),
    exit_m: tuple[float, float] = (0.0, -600.0),
) -> dict:
    """A 2.A7 route: the four markers SP, X (entry), CM and WP (exit). The marker positions are (metres east, metres
    north) of the circle centre `centre`."""

    def at(offset: tuple[float, float]) -> tuple[float, float]:
        return local_point(centre, offset[0], -offset[1])

    return {
        "type": "FeatureCollection",
        "features": [
            circle_marker_feature("circle_start_marker", "SP", at(start_m)),
            circle_marker_feature("circle_entry_marker", "X", at(entry_m)),
            circle_marker_feature("circle_center_marker", "CM", centre),
            circle_marker_feature("circle_exit_marker", "WP", at(exit_m)),
        ],
    }


def runway_gate_feature(
    kind: str, start: tuple[float, float], along_m: float, half_length_m: float = 150.0, name: Optional[str] = None
) -> dict:
    """A take-off ("takeoff") or landing ("landing") gate across the route east of `start`, `along_m` metres from it,
    `half_length_m` to each side, as the route editor saves it. Aircraft flying east cross it in the proper direction."""
    first, second = local_point(start, along_m, -half_length_m), local_point(start, along_m, half_length_m)
    return {
        "type": "Feature",
        "properties": {
            "id": f"{kind}-gate",
            "name": name or f"{kind.title()} 1",
            "gateType": kind,
            "featureType": f"{kind}_gate",
        },
        "geometry": {"type": "LineString", "coordinates": [[first[1], first[0]], [second[1], second[0]]]},
    }


def landing_area_feature(
    start: tuple[float, float], along_m: tuple[float, float], across_m: tuple[float, float], name: str = "Landing area"
) -> dict:
    """The landing area polygon of 2.B3 (the area between `along_m` metres east of `start` and `across_m` metres
    south of the line, as (from, to) pairs)."""
    corners = [
        local_point(start, along_m[0], across_m[0]),
        local_point(start, along_m[1], across_m[0]),
        local_point(start, along_m[1], across_m[1]),
        local_point(start, along_m[0], across_m[1]),
    ]
    ring = [[lon, lat] for lat, lon in corners]
    ring.append(ring[0])
    return {
        "type": "Feature",
        "properties": {
            "id": "landing-area",
            "name": name,
            "polygonType": "duration_landing_area",
            "featureType": "zone",
        },
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


@dataclass
class SimulatedTask:
    """Everything `build_task` created."""

    contest: object
    editable_route: object
    route: object
    navigation_task: object
    scorecard: object
    contestant: object
    whole_second_gate_times: bool = False

    @property
    def effective_waypoints(self) -> list:
        from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints

        return get_effective_route_waypoints(self.navigation_task, contestant=self.contestant)

    @property
    def gate_times(self) -> dict:
        return self.contestant.gate_times

    @property
    def projector(self) -> Projector:
        return self.navigation_task.get_projector()

    def generate_track(self, deviations: Iterable[Deviation] = (), **options) -> list[SimPosition]:
        """A track over this task's effective waypoints and gate times, flown in the task's own projection."""
        options.setdefault("projector", self.projector)
        return generate_track(self.effective_waypoints, self.gate_times, deviations=deviations, **options)

    def run(self, positions: Sequence[SimPosition]) -> "ScoringResult":
        return run_flight(self.contestant, positions)

    def declare(self, declaration_payload: dict) -> "SimulatedTask":
        """The same pilot with a (new) declaration compiled, as the declaration page would save it."""
        from display.models import Contestant
        from display.services.contestant_task_compiler import ContestantTaskCompiler

        ContestantTaskCompiler(self.contestant).compile(declaration_payload=declaration_payload, force=True)
        contestant = Contestant.objects.get(pk=self.contestant.pk)
        if self.whole_second_gate_times:
            contestant = _round_compiled_gate_times(contestant)
        return replace(self, contestant=contestant)

    def crossings(self, positions: Sequence[SimPosition], gates: Optional[Iterable[str]] = None) -> dict:
        """Every crossing of the gate lines in `positions`, per gate name (see `gate_crossings`)."""
        return gate_crossings(self.effective_waypoints, self.gate_times, positions, self.projector, gates)


def _create_contestant(
    navigation_task,
    number: int,
    takeoff_time: datetime.datetime,
    declaration_payload: Optional[dict],
    air_speed: float,
    wind_speed: float,
    wind_direction: float,
    minutes_to_starting_point: int,
    adaptive_start: bool = False,
):
    """A compiled contestant on `navigation_task`. Must be called with the Traccar mocks in place."""
    from display.models import Aeroplane, Contestant, Crew, Person, Team
    from display.services.contestant_task_compiler import ContestantTaskCompiler

    # Persons need distinct e-mail addresses and aeroplanes distinct registrations, or a second task in one test fails.
    unique = uuid.uuid4().hex[:8]
    person = Person.objects.create(first_name="Sim", last_name=f"Pilot {number}", email=f"sim-{unique}@example.com")
    team = Team.objects.create(
        crew=Crew.objects.create(member1=person),
        aeroplane=Aeroplane.objects.create(registration=f"LN-{unique}"),
    )
    contestant = Contestant.objects.create(
        navigation_task=navigation_task,
        team=team,
        takeoff_time=takeoff_time,
        tracker_start_time=takeoff_time - datetime.timedelta(minutes=30),
        finished_by_time=takeoff_time + datetime.timedelta(hours=2),
        tracker_device_id=f"simulated-flight-{number}",
        contestant_number=number,
        minutes_to_starting_point=minutes_to_starting_point,
        air_speed=air_speed,
        wind_direction=wind_direction,
        wind_speed=wind_speed,
        adaptive_start=adaptive_start,
    )
    ContestantTaskCompiler(contestant).compile(declaration_payload=declaration_payload, force=True)
    contestant.refresh_from_db()
    return contestant


def _round_compiled_gate_times(contestant):
    """Round the compiled gate times to the nearest whole second, as gate times are published in a briefing. The
    calculated times carry fractions of a second, which makes the timing error of a crossing (measured to the whole
    second) ambiguous whenever a fraction is close to one half."""
    from display.models import Contestant

    config = contestant.contestanttaskconfiguration
    rounded = {}
    for name, value in (config.compiled_gate_times_payload or {}).items():
        time = datetime.datetime.fromisoformat(value) if isinstance(value, str) else value
        whole = time.replace(microsecond=0) + datetime.timedelta(seconds=1 if time.microsecond >= 500_000 else 0)
        rounded[name] = whole.isoformat()
    config.compiled_gate_times_payload = rounded
    config.save(update_fields=["compiled_gate_times_payload"])
    return Contestant.objects.get(pk=contestant.pk)


def build_task(
    route_geojson: dict,
    *,
    task_type: Optional[str] = None,
    task_subtype: Optional[str] = None,
    scorecard_shortcut: str = "FAI Precision no procedure turns",
    configure_scorecard: Optional[Callable] = None,
    declaration_payload: Optional[dict] = None,
    rounded_corners: Optional[bool] = None,
    corridor_width: Optional[float] = None,
    takeoff_time: datetime.datetime = datetime.datetime(2020, 8, 1, 8, 5, tzinfo=UTC),
    air_speed: float = 75,
    wind_speed: float = 0,
    wind_direction: float = 0,
    minutes_to_starting_point: int = 6,
    name: str = "Simulated task",
    whole_second_gate_times: bool = False,
    adaptive_start: bool = False,
) -> SimulatedTask:
    """Create a compiled contestant on a task the way the wizard does. Needs the test database.

    `route_geojson` is the EditableRoute feature collection. `configure_scorecard` may adjust the original scorecard
    (e.g. set config values) before the task is created; it is saved afterwards. `add_contestant` adds more pilots to
    the same task. `whole_second_gate_times` rounds the compiled gate times to whole seconds (also after `declare`).
    """
    from display.default_scorecards.create_scorecards import create_scorecards
    from display.models import Contest, EditableRoute, NavigationTask, Scorecard
    from display.utilities.task_types import PRECISION
    from utilities.mock_utilities import TraccarMock

    task_type = task_type or PRECISION
    with (
        patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock),
        patch("display.signals.get_traccar_instance", return_value=TraccarMock),
    ):
        create_scorecards()
        scorecard = Scorecard.get_originals().get(shortcut_name=scorecard_shortcut)
        if configure_scorecard:
            configure_scorecard(scorecard)
            scorecard.save(update_fields=["config"])
        editable_route = EditableRoute.objects.create(name=f"{name} route", route=route_geojson)
        route = editable_route.create_route(
            task_type, scorecard, rounded_corners, corridor_width, task_subtype=task_subtype
        )
        now = datetime.datetime.now(UTC)
        contest = Contest.objects.create(
            name=f"{name} contest {uuid.uuid4().hex[:8]}", start_time=now, finish_time=now, time_zone="Europe/Oslo"
        )
        task_arguments = {}
        if task_subtype:
            task_arguments["task_subtype"] = task_subtype
        navigation_task = NavigationTask.create(
            name=name,
            contest=contest,
            route=route,
            editable_route=editable_route,
            original_scorecard=scorecard,
            start_time=now,
            finish_time=now,
            **task_arguments,
        )
        contestant = _create_contestant(
            navigation_task,
            1,
            takeoff_time,
            declaration_payload,
            air_speed,
            wind_speed,
            wind_direction,
            minutes_to_starting_point,
            adaptive_start,
        )
        if whole_second_gate_times:
            contestant = _round_compiled_gate_times(contestant)
    return SimulatedTask(
        contest, editable_route, route, navigation_task, scorecard, contestant, whole_second_gate_times
    )


def add_contestant(
    task: SimulatedTask,
    *,
    declaration_payload: Optional[dict] = None,
    takeoff_time: Optional[datetime.datetime] = None,
    air_speed: float = 75,
    wind_speed: float = 0,
    wind_direction: float = 0,
    minutes_to_starting_point: int = 6,
) -> SimulatedTask:
    """Another pilot on the same task: a new compiled contestant (number 2, 3, ...) sharing the task's route and
    scorecard. The result is a SimulatedTask for that pilot, so it can generate tracks and run them."""
    from utilities.mock_utilities import TraccarMock

    number = task.navigation_task.contestant_set.count() + 1
    with (
        patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock),
        patch("display.signals.get_traccar_instance", return_value=TraccarMock),
    ):
        contestant = _create_contestant(
            task.navigation_task,
            number,
            takeoff_time or task.contestant.takeoff_time,
            declaration_payload,
            air_speed,
            wind_speed,
            wind_direction,
            minutes_to_starting_point,
        )
        if task.whole_second_gate_times:
            contestant = _round_compiled_gate_times(contestant)
    return replace(task, contestant=contestant)


# ---------------------------------------------------------------------------------------------------------------------
# Running a flight through the real calculators and score application
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class ScoringResult:
    """What a simulated flight produced.

    For a task of the penalty model `score` is the contestant's total. For a task of the quality model it is the task
    score P as the database holds it when it is read, after the task-level normalisation: so after all the flights of the
    task have been run it is each contestant's final P (a later, better flight of another contestant lowers it). When the
    same contestant has flown again since (a test that flies one contestant several times), the result keeps the P and
    Q it had at the end of its own flight. `raw_quality` is the raw score Q.
    """

    messages: list[UpdateScoreMessage]
    final_total: float
    score_by_type: dict[str, float]
    gate_passing_times: dict[str, Optional[datetime.datetime]] = field(default_factory=dict)
    missed_gates: list[str] = field(default_factory=list)
    contestant: object = None
    quality_task: bool = False
    _snapshot: Optional[tuple[float, float, float]] = field(default=None, repr=False)

    def _track(self):
        from display.models import ContestantTrack

        return ContestantTrack.objects.get(contestant=self.contestant)

    def _values(self) -> tuple[float, float, float]:
        """(P, Q, percentage penalty): the database's if this is the contestant's latest flight, else the snapshot."""
        if _LATEST_RESULT.get(self.contestant.pk) != id(self):
            return self._snapshot
        track = self._track()
        return track.score, track.raw_quality, track.percentage_penalty

    @property
    def score(self) -> float:
        return self._values()[0] if self.quality_task else self.final_total

    @property
    def raw_quality(self) -> Optional[float]:
        """Q of a quality task (None for the penalty model)."""
        return self._values()[1] if self.quality_task else None

    @property
    def percentage_penalty(self) -> float:
        return self._values()[2] if self.quality_task else 0.0

    def messages_of_type(self, score_type: str) -> list[UpdateScoreMessage]:
        return [message for message in self.messages if message.score_type == score_type]

    def summary(self) -> list[tuple]:
        """The messages as plain tuples, for comparing two runs (messages hold Gate objects)."""
        return [
            (
                message.time,
                message.gate.name,
                message.score,
                message.message,
                message.score_type,
                message.annotation_type,
                message.planned,
                message.actual,
            )
            for message in self.messages
        ]


# The latest ScoringResult (by id) of each contestant, see ScoringResult._values.
_LATEST_RESULT: dict[int, int] = {}


def make_score_applier(contestant) -> ContestantProcessor:
    """A bare ContestantProcessor (no Redis/Traccar/threads) that can apply score messages. A task of the penalty model
    is applied without side effects (the total is kept in memory); a task of the quality model with them, because its
    scores are derived from the score log."""
    from display.services.task_scoring import initial_track_score, is_quality_task

    processor = object.__new__(ContestantProcessor)
    processor.contestant = contestant
    processor.scorecard = contestant.navigation_task.scorecard
    processor.accumulated_scores = ScoreAccumulator()
    processor.output = LiveCalculatorOutput(contestant)
    processor.suppress_side_effects = not is_quality_task(contestant.navigation_task)
    processor.score = initial_track_score(contestant.navigation_task)
    return processor


def _start_quality_flight(contestant):
    """What ContestantProcessor.__init__ does for a quality task: a clean start with the calculator running."""
    from display.models import ContestantTrack
    from display.services.task_scoring import refresh_contestant_quality

    contestant.reset_track_and_score()
    ContestantTrack.objects.filter(contestant=contestant).update(calculator_started=True)
    refresh_contestant_quality(contestant)


def run_flight(contestant, positions: Sequence[SimPosition], projector: Optional[Projector] = None) -> ScoringResult:
    """Feed `positions` through the contestant's calculators and apply every score message.

    Mirrors ContestantProcessor.run: calculate_score per position, finished_processing at the end (only when there
    were positions), with each emitted UpdateScoreMessage applied by update_score_from_thread in emission order.
    """
    from display.services.task_scoring import is_quality_task

    projector = projector or contestant.navigation_task.get_projector()
    quality = is_quality_task(contestant.navigation_task)
    if quality:
        _start_quality_flight(contestant)
    queue = Queue()
    orchestrator = calculator_factory(contestant, queue, live_processing=False, projector=projector)
    processor = make_score_applier(contestant)
    messages: list[UpdateScoreMessage] = []

    def apply_queued_messages():
        while not queue.empty():
            message = queue.get_nowait()
            processor.update_score_from_thread(message)
            messages.append(message)

    for position in positions:
        orchestrator.calculate_score(position.to_received_position(contestant))
        apply_queued_messages()
    if positions:
        orchestrator.finished_processing()
        apply_queued_messages()
        if quality:
            # What the processor does when the flight ends (ContestantTrack.set_calculator_finished)
            from display.models import ContestantTrack
            from display.services.task_scoring import refresh_contestant_quality

            ContestantTrack.objects.filter(contestant=contestant).update(calculator_finished=True)
            refresh_contestant_quality(contestant)

    passing_times = {}
    missed = []
    for calculator in orchestrator.calculators:
        if isinstance(calculator, GateCalculator):
            for gate in calculator.gates:
                passing_times[gate.name] = gate.passing_time
                if gate.missed:
                    missed.append(gate.name)
    result = ScoringResult(
        messages=messages,
        final_total=processor.score,
        score_by_type=dict(processor.accumulated_scores.related_score),
        gate_passing_times=passing_times,
        missed_gates=missed,
        contestant=contestant,
        quality_task=quality,
    )
    if quality:
        from display.models import ContestantTrack

        track = ContestantTrack.objects.get(contestant=contestant)
        result._snapshot = (track.score, track.raw_quality, track.percentage_penalty)
        _LATEST_RESULT[contestant.pk] = id(result)
    return result


def waypoint(name: str, latitude: float, longitude: float, width_nm: float = 1.0) -> SimpleNamespace:
    """A minimal waypoint for generating tracks without a database."""
    return SimpleNamespace(name=name, latitude=latitude, longitude=longitude, width=width_nm)
