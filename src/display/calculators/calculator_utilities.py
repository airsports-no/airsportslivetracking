import datetime
import math
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely.geometry import LineString, Point, Polygon

from display.models.contestant_utility_models import ContestantReceivedPosition
from display.utilities.coordinate_utilities import (
    bearing_difference,
    calculate_bearing,
    to_rad,
)


def distance_between_gates(gate1, gate2):
    # This might still need to stay lat/lon if used outside calculation loop for general distance
    from display.utilities.coordinate_utilities import calculate_distance_lat_lon

    return calculate_distance_lat_lon((gate1.latitude, gate1.longitude), (gate2.latitude, gate2.longitude))


def bearing_between(gate1, gate2):
    return calculate_bearing((gate1.latitude, gate1.longitude), (gate2.latitude, gate2.longitude))


# Below this separation, two consecutive GPS fixes are indistinguishable from positional noise
# (typical consumer GPS accuracy is a few metres) - the direction of that displacement vector is
# essentially random, not the aircraft's real heading. See travel_bearing_from_track.
MINIMUM_BEARING_BASELINE_METRES = 10.0
# Bounds how far back travel_bearing_from_track will search for an adequately-separated pair, so
# a long stationary/very-slow spell (parked, holding) can't make it scan the whole track history.
MAXIMUM_BEARING_LOOKBACK_POSITIONS = 30


def travel_bearing_from_track(
    track: Sequence[ContestantReceivedPosition],
    minimum_baseline_metres: float = MINIMUM_BEARING_BASELINE_METRES,
    maximum_lookback: int = MAXIMUM_BEARING_LOOKBACK_POSITIONS,
) -> Optional[float]:
    """
    The bearing of travel at the end of `track`, found by walking backward from the most recent
    position until reaching one at least `minimum_baseline_metres` away from it (bounded to the
    last `maximum_lookback` positions).

    A naive bearing_between(track[-2], track[-1]) is unreliable whenever those two positions
    happen to be near-duplicates - e.g. a ~1m displacement while the aircraft is doing 80-100kt
    (should cover ~40-50m/s) falsely computed as a 90+ degree bearing change and triggered a
    spurious backtracking penalty in production (issue #801). Walking back for a real baseline
    fixes this without needing to identify *why* the close pair occurred (duplicate/retried
    report, GPS multipath, or any other cause).

    Returns None if no adequately-separated pair exists within the lookback window (e.g. the
    aircraft is genuinely stationary or holding) - callers should fall back to their own last
    known-good bearing, or otherwise treat direction as indeterminate.
    """
    from display.utilities.coordinate_utilities import calculate_distance_lat_lon

    track_length = len(track)
    if track_length < 2:
        return None
    last_position = track[-1]
    # Indexed one at a time (track[-2], track[-3], ...) rather than sliced: the live orchestrator
    # passes a bounded collections.deque here (see Orchestrator.track), which supports negative
    # indexing but not slicing.
    lookback = min(maximum_lookback, track_length - 1)
    for i in range(2, lookback + 2):
        candidate = track[-i]
        distance = calculate_distance_lat_lon(
            (candidate.latitude, candidate.longitude),
            (last_position.latitude, last_position.longitude),
        )
        if distance >= minimum_baseline_metres:
            return calculate_bearing(
                (candidate.latitude, candidate.longitude), (last_position.latitude, last_position.longitude)
            )
    return None


def load_track_points_traccar_csv(points: list[tuple[datetime.datetime, float, float]]):
    positions = []
    for point in points:
        positions.append(
            {
                "time": point[0].isoformat(),
                "latitude": point[1],
                "longitude": point[2],
                "altitude": 0,
                "speed": 0,
                "course": 0,
                "battery_level": 100,
            }
        )
    return positions


def round_time_minute(dt=None, round_to=60):
    """Round a datetime object to any time laps in seconds
    dt : datetime.datetime object, default now.
    roundTo : Closest number of seconds to round to, default 1 minute.
    """
    if dt is None:
        dt = datetime.datetime.now()
    seconds = (dt.replace(tzinfo=None) - dt.min).seconds
    rounding = (seconds + round_to / 2) // round_to * round_to
    return dt + datetime.timedelta(0, rounding - seconds, -dt.microsecond)


def round_time_second(obj: datetime.datetime) -> datetime.datetime:
    if obj.microsecond >= 500_000:
        obj += datetime.timedelta(seconds=1)
    return obj.replace(microsecond=0)


def project_position(
    latitude: float, longitude: float, course: float, turning_rate: float, speed: float, seconds: float
) -> tuple[float, float]:
    """

    :param seconds: Number of seconds into the future to project the position
    :param latitude:
    :param longitude:
    :param turning_rate: degrees/second
    :param speed: knots
    :return: new position
    """
    from display.utilities.coordinate_utilities import project_position_lat_lon

    speed_per_second = speed / 3600  # nm/s
    if turning_rate == 0:
        distance = speed_per_second * seconds  # nm
        return project_position_lat_lon((latitude, longitude), course, distance * 1852)

    total_angle = turning_rate * seconds  # degrees
    circle_time = 360 / turning_rate  # seconds
    circumference = speed_per_second * circle_time  # nm
    circle_radius = circumference / (2 * np.pi)  # nm
    distance = 2 * circle_radius * np.sin(np.deg2rad(total_angle / 2))  # nm
    projected_heading = course + total_angle  # degrees
    return project_position_lat_lon((latitude, longitude), projected_heading, distance * 1852)


if TYPE_CHECKING:
    from display.utilities.coordinate_utilities import Projector


def closest_approach_of_segment_to_point(
    x1: float, y1: float, x2: float, y2: float, cx: float, cy: float
) -> Tuple[float, float]:
    """
    The closest the segment (x1, y1) - (x2, y2) comes to the point (cx, cy), in the unit of the (projected, metric)
    coordinates. Returns (distance, fraction), where fraction in [0, 1] is how far along the segment the closest point
    lies (0 at the start). A zero-length segment gives its single point and fraction 0.
    """
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(cx - x1, cy - y1), 0.0
    fraction = max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / length_sq))
    return math.hypot(cx - (x1 + fraction * dx), cy - (y1 + fraction * dy)), fraction


def time_to_intersection(
    track: Sequence[ContestantReceivedPosition],
    projector: "Projector",
    gate_line: Tuple[Tuple[float, float], Tuple[float, float]],
) -> Optional[datetime.datetime]:
    """
    Returns the time the track intersects the gate line, or None if no intersection is found.
    """
    if len(track) < 2:
        return None

    p1 = track[-2]
    p2 = track[-1]

    # Use projected coordinates if available, otherwise project them
    if p1.projected_x is None or p1.projected_y is None:
        proj1 = projector.project_point(p1.latitude, p1.longitude)
        p1_x, p1_y = proj1.projected_x, proj1.projected_y
    else:
        p1_x, p1_y = p1.projected_x, p1.projected_y

    if p2.projected_x is None or p2.projected_y is None:
        proj2 = projector.project_point(p2.latitude, p2.longitude)
        p2_x, p2_y = proj2.projected_x, proj2.projected_y
    else:
        p2_x, p2_y = p2.projected_x, p2.projected_y

    # Project gate line
    g1_proj = projector.project_point(gate_line[0][0], gate_line[0][1])
    g2_proj = projector.project_point(gate_line[1][0], gate_line[1][1])
    g1_x, g1_y = g1_proj.projected_x, g1_proj.projected_y
    g2_x, g2_y = g2_proj.projected_x, g2_proj.projected_y

    # Line intersection math
    denom = (p2_x - p1_x) * (g2_y - g1_y) - (p2_y - p1_y) * (g2_x - g1_x)
    if denom == 0:
        return None

    ua = ((g2_x - g1_x) * (p1_y - g1_y) - (g2_y - g1_y) * (p1_x - g1_x)) / denom
    ub = ((p2_x - p1_x) * (p1_y - g1_y) - (p2_y - p1_y) * (p1_x - g1_x)) / denom

    if 0 <= ua <= 1 and 0 <= ub <= 1:
        # Intersection found between p1 and p2
        seconds_diff = (p2.time - p1.time).total_seconds()
        intersection_time = p1.time + datetime.timedelta(seconds=ua * seconds_diff)
        return intersection_time

    return None


class PolygonHelper:
    def __init__(self, projector):
        self.projector = projector
        self._bounds_cache = {}

    def build_polygon(self, path):
        """
        path is expected to be a list of [lng, lat] coordinates (GeoJSON style)
        """
        line = []
        for element in path:
            p = self.projector.project_point(element[1], element[0])
            line.append((p.projected_x, p.projected_y))
        return Polygon(line)

    def check_inside_polygons(
        self,
        polygons: list[tuple[int, Polygon]],
        projected_x: Optional[float] = None,
        projected_y: Optional[float] = None,
    ) -> list[int]:
        """
        Returns a list of PKs of the polygons the position is inside.
        """
        if projected_x is None or projected_y is None:
            raise ValueError(f"Position is missing projected coordinates")
        x, y = projected_x, projected_y

        p = Point(x, y)
        incursions = []
        for zone_pk, poly in polygons:
            if poly not in self._bounds_cache:
                self._bounds_cache[poly] = poly.bounds

            minx, miny, maxx, maxy = self._bounds_cache[poly]
            if not (minx <= x <= maxx and miny <= y <= maxy):
                continue
            if poly.contains(p):
                incursions.append(zone_pk)
        return incursions

    def distance_from_point_to_polygons(
        self,
        polygons: list[tuple[str, Polygon]],
        projected_x: Optional[float] = None,
        projected_y: Optional[float] = None,
    ) -> dict[str, float]:
        """
        Returns a mapping of polygon IDs to Euclidean distance in meters.
        """
        if projected_x is None or projected_y is None:
            raise ValueError(f"Position is missing projected coordinates")
        x, y = projected_x, projected_y

        p = Point(x, y)
        distances = {}
        for name, polygon in polygons:
            distances[name] = polygon.exterior.distance(p)
        return distances

    def time_to_intersection(
        self,
        polygons: list[tuple[str, Polygon]],
        bearing: float,
        speed: float,
        turning_rate: float,
        lookahead_seconds: int,
        lookahead_step: int = 2,
        from_inside: bool = False,
        projected_x: float = None,
        projected_y: float = None,
    ) -> dict[str, float]:
        """
        Returns the number of seconds until a possible intersect of any polygon from the current position with projected speed and turning rate
        """
        if projected_x is None or projected_y is None:
            raise ValueError(f"Position is missing projected coordinates")
        start_x, start_y = projected_x, projected_y

        speed_per_second = 1852 * speed / 3600  # m/s
        intersection_times = {}

        # Fast distance check first
        distances = self.distance_from_point_to_polygons(polygons, projected_x, projected_y)
        maximum_distance = speed_per_second * lookahead_seconds

        remaining_polygons = []
        for name, poly in polygons:
            if distances.get(name, float("inf")) <= maximum_distance:
                remaining_polygons.append((name, poly))
            else:
                intersection_times[name] = lookahead_seconds

        if not remaining_polygons:
            return intersection_times

        current_x, current_y = start_x, start_y
        current_bearing = bearing

        for second in range(lookahead_step, lookahead_seconds + 1, lookahead_step):
            if len(intersection_times) == len(polygons):
                break

            # Project path in metric space directly!
            # Use basic trigonometry on the metric AEQD plane.
            # Bearing is from North, clockwise.
            # x = east, y = north
            current_bearing = (current_bearing + turning_rate * lookahead_step) % 360
            dist = speed_per_second * lookahead_step

            next_x = current_x + dist * np.sin(np.deg2rad(current_bearing))
            next_y = current_y + dist * np.cos(np.deg2rad(current_bearing))

            line_segment = LineString([(current_x, current_y), (next_x, next_y)])

            current_x, current_y = next_x, next_y

            for name, poly in remaining_polygons:
                if name not in intersection_times:
                    intersects = line_segment.intersects(poly)
                    if (not from_inside and intersects) or (from_inside and not intersects):
                        intersection_times[name] = second

        return intersection_times


def get_shortest_intersection_time(
    track: list[ContestantReceivedPosition],
    polygon_helper: PolygonHelper,
    zone_polygons: list[tuple[str, Polygon]],
    lookahead_seconds: int,
    from_inside: bool = False,
) -> float:
    if len(track) > 3:
        last_pos = track[-1]
        prev_pos = track[-3]

        time_diff = (last_pos.time - prev_pos.time).total_seconds()
        if time_diff > 0:
            turning_rate = bearing_difference(prev_pos.course, last_pos.course) / time_diff
        else:
            turning_rate = 0

        intersection_times = polygon_helper.time_to_intersection(
            zone_polygons,
            last_pos.course,
            last_pos.speed,
            turning_rate,
            lookahead_seconds,
            from_inside=from_inside,
            projected_x=getattr(last_pos, "projected_x", None),
            projected_y=getattr(last_pos, "projected_y", None),
        )
        return min([lookahead_seconds] + list(intersection_times.values()))
    return lookahead_seconds


def refresh_contestant_in_place(contestant) -> None:
    """
    Reloads the contestant's own fields from the database without replacing the objects attached to it.

    A plain contestant.refresh_from_db() throws away the cached contestanttrack, and the next contestant.contestanttrack
    is a new object: the live calculators then work with several copies of the track (the processor's own, the one the
    orchestrator and the calculators reach through the contestant), each knowing only what it changed itself. Reloading
    just the contestant's fields keeps the one track object, which is refreshed in place where the processor does it
    (ContestantTrack.refresh_from_db), so there is a single copy to be right about.
    """
    contestant.refresh_from_db(fields=[field.name for field in type(contestant)._meta.concrete_fields])
