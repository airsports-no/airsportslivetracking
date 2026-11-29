"""
The bend of the segment the contestants see at an unknown-leg point (task 2.A5).

The contestants' map does not stop at an unknown-leg point: the drawn segment goes on along the point's extension
waypoints, and the contestant has to recognise the feature in the photo to know where to turn. A visible bend in that
segment at the point gives the point away. The bend is the change of direction between the segment arriving at the point
and the segment leaving it towards the first extension waypoint, each as the contestants see it: for a curved leg the
direction of the curve at the point (its tangent), not of its chord. Zero means the drawn segment passes straight, or
smoothly, through the point. A point with no extension waypoint (the pilot leaves at the end of the drawn segment) has no
outgoing direction, and a chained point (see chained_unknown_legs) lies on no drawn segment: the measure does not apply.

A bend is a warning, never a failed requirement: the route is still valid for the task, and an organiser may want it.
"""

from dataclasses import dataclass

from display.utilities.coordinate_utilities import bearing_difference, calculate_bearing
from display.utilities.gate_definitions import DUMMY, SECRETPOINT, UNKNOWN_LEG

# Below this, the segment counts as passing straight through the point. A point clicked by hand is never exactly on the line,
# so some tolerance is needed. The flight orders print at 1:25,000 to 1:300,000 with a line about 1 mm wide (3 pt). A bend
# of 2.5 degrees moves the end of a 1 NM extension sideways by 81 m: 0.4 mm on paper at 1:200,000, less than the width of
# the line, so nobody sees it; 1.6 mm at 1:50,000 and 3.2 mm at 1:25,000, where it starts to show. In the editor at a zoom
# where a 2 NM extension fills a third of the screen, a click 3 pixels off the line is about 1 degree, so a careful click
# is inside the tolerance and a careless one is not. The same value is in
# react_vite/src/features/route-editor/unknownLegBend.json, which the route editor reads (a test keeps them equal).
UNKNOWN_LEG_BEND_TOLERANCE_DEGREES = 2.5

UNKNOWN_LEG_BEND_WARNING_KEY = "unknown_leg_bend"

# The property of a route waypoint (a GeoJSON feature of the stored route) that marks it as the first waypoint of a drawn
# segment that is not yet connected to the one before it: there is no leg between the two. The route editor sets it while
# a 2.A5 route is half built (the segments are drawn, the places where the pilot leaves them are not yet chosen) and
# removes it when the segments are connected, so a finished route never has it.
STARTS_NEW_SEGMENT_PROPERTY = "startsNewSegment"


def chained_unknown_legs(editable_route) -> list[dict]:
    """
    The chained unknown-leg points of the route: those whose previous waypoint (hidden gates do not count) is an
    unknown-leg point as well. The true route leaves the first for the second and then for the next segment, and the
    pilot follows a second course after recognising the second photo. A chained point lies on no drawn segment, so it
    has no extension waypoints and appears on the contestants' map in no form.
    """
    chained = []
    previous_type = None
    for waypoint in editable_route.get_ordered_track_waypoints():
        point_type = waypoint.get("properties", {}).get("pointType")
        if point_type in (SECRETPOINT, DUMMY):
            continue
        if point_type == UNKNOWN_LEG and previous_type == UNKNOWN_LEG:
            chained.append(waypoint)
        previous_type = point_type
    return chained


def unknown_leg_bend_message(point_name: str, bend_degrees: float) -> str:
    """What is wrong, why it matters and how to fix it, in the words the route editor uses as well."""
    return (
        f'The segment turns {bend_degrees:.0f} degrees at the unknown-leg point "{point_name}", so contestants can see '
        "where it is. Choose a place where the segment runs straight on or curves smoothly."
    )


@dataclass(frozen=True)
class UnknownLegBend:
    """An unknown-leg point where the segment the contestants see bends."""

    point_name: str
    # Always positive: how far the segment turns, in degrees.
    bend_degrees: float
    # Which way it turns: "left" or "right".
    direction: str

    @property
    def message(self) -> str:
        return unknown_leg_bend_message(self.point_name, self.bend_degrees)


@dataclass(frozen=True)
class RouteWarning:
    """Something about a route that is worth knowing but does not stop it from being used."""

    key: str
    message: str
    # The names of the points the warning is about.
    points: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"key": self.key, "message": self.message, "points": list(self.points)}


def _lat_lon(feature: dict) -> tuple[float, float]:
    longitude, latitude = feature["geometry"]["coordinates"][:2]
    return latitude, longitude


def _control(feature: dict) -> tuple[float, float] | None:
    properties = feature.get("properties", {})
    if properties.get("segmentType") != "curved":
        return None
    control_lat, control_lng = properties.get("controlLat"), properties.get("controlLng")
    if control_lat is None or control_lng is None:
        return None
    return control_lat, control_lng


def inbound_bearing(previous: dict, point: dict) -> float:
    """The direction of the leg from [previous] where it arrives at [point]: the curve's end tangent when it is curved."""
    here = _lat_lon(point)
    control = _control(point)
    if control is not None and control != here:
        return calculate_bearing(control, here)
    return (calculate_bearing(here, _lat_lon(previous)) + 180.0) % 360.0


def outbound_bearing(point: dict, extension: dict) -> float:
    """The direction of the leg from [point] to its first [extension] waypoint where it leaves [point]: the curve's start
    tangent when it is curved."""
    here = _lat_lon(point)
    control = _control(extension)
    if control is not None and control != here:
        return calculate_bearing(here, control)
    return calculate_bearing(here, _lat_lon(extension))


def unknown_leg_bends(
    editable_route, tolerance_degrees: float = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES
) -> list[UnknownLegBend]:
    """The unknown-leg points of the route whose drawn segment bends by more than [tolerance_degrees]. A point without an
    extension waypoint, or the first point of the route, has nothing to compare and is not reported."""
    if editable_route is None or not isinstance(editable_route.route, dict) or "features" not in editable_route.route:
        return []
    waypoints = editable_route.get_ordered_track_waypoints()
    extensions: dict[str, list[dict]] = {}
    for feature in editable_route.get_features_type("dummy_branch_waypoint"):
        trigger_id = feature.get("properties", {}).get("triggerPointId")
        if trigger_id:
            extensions.setdefault(trigger_id, []).append(feature)
    # A chained point lies on no drawn segment: the measure does not apply, whatever waypoints an older route has on it
    chained_ids = {item.get("properties", {}).get("id") for item in chained_unknown_legs(editable_route)}
    bends = []
    for index, waypoint in enumerate(waypoints):
        properties = waypoint.get("properties", {})
        if index == 0 or properties.get("pointType") != UNKNOWN_LEG or not properties.get("id"):
            continue
        if properties["id"] in chained_ids:
            continue
        branch = sorted(
            extensions.get(properties["id"], []), key=lambda item: item["properties"].get("branchSequence") or 0
        )
        if not branch:
            continue
        turn = bearing_difference(
            inbound_bearing(waypoints[index - 1], waypoint), outbound_bearing(waypoint, branch[0])
        )
        if abs(turn) > tolerance_degrees:
            bends.append(UnknownLegBend(properties.get("name") or "", abs(turn), "right" if turn > 0 else "left"))
    return bends


def get_route_warnings(editable_route) -> list[RouteWarning]:
    """What is worth a warning in [editable_route] without making it invalid for any task type."""
    return [
        RouteWarning(UNKNOWN_LEG_BEND_WARNING_KEY, bend.message, (bend.point_name,))
        for bend in unknown_leg_bends(editable_route)
    ]
