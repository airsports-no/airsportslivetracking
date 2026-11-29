"""
The bend of the line the contestants see at an unknown-leg point (task 2.A5).

The contestants' map does not stop at an unknown-leg point: the drawn line goes on along the point's extension waypoints,
and the contestant has to recognise the feature in the photo to know where to turn. A visible bend in that line at the
point gives the point away. The bend is the change of direction between the line arriving at the point and the line
leaving it towards the first extension waypoint, each as the contestants see it: for a curved leg the direction of the
curve at the point (its tangent), not of its chord. Zero means the drawn line passes straight, or smoothly, through the
point.

A bend is a warning, never a failed requirement: the route is still valid for the task, and an organiser may want it.
"""

from dataclasses import dataclass

from display.utilities.coordinate_utilities import bearing_difference, calculate_bearing
from display.utilities.gate_definitions import UNKNOWN_LEG

# Below this, the line counts as passing straight through the point. A point clicked by hand is never exactly on the line,
# so some tolerance is needed. The flight orders print at 1:25,000 to 1:300,000 with a line about 1 mm wide (3 pt). A bend
# of 2.5 degrees moves the end of a 1 NM extension sideways by 81 m: 0.4 mm on paper at 1:200,000, less than the width of
# the line, so nobody sees it; 1.6 mm at 1:50,000 and 3.2 mm at 1:25,000, where it starts to show. In the editor at a zoom
# where a 2 NM extension fills a third of the screen, a click 3 pixels off the line is about 1 degree, so a careful click
# is inside the tolerance and a careless one is not. The same value is in
# react_vite/src/features/route-editor/unknownLegBend.json, which the route editor reads (a test keeps them equal).
UNKNOWN_LEG_BEND_TOLERANCE_DEGREES = 2.5

UNKNOWN_LEG_BEND_WARNING_KEY = "unknown_leg_bend"


def unknown_leg_bend_message(point_name: str, bend_degrees: float) -> str:
    """What is wrong, why it matters and how to fix it, in the words the route editor uses as well."""
    return (
        f'The line bends {bend_degrees:.0f} degrees at the unknown-leg point "{point_name}". Contestants can see where '
        "the line bends, and that shows them where the point is. Move the first extension waypoint onto the "
        "continuation of the leg, or curve the leg."
    )


@dataclass(frozen=True)
class UnknownLegBend:
    """An unknown-leg point where the line the contestants see bends."""

    point_name: str
    # Always positive: how far the line turns, in degrees.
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
    """The unknown-leg points of the route whose drawn line bends by more than [tolerance_degrees]. A point without an
    extension waypoint, or the first point of the route, has nothing to compare and is not reported."""
    if editable_route is None or not isinstance(editable_route.route, dict) or "features" not in editable_route.route:
        return []
    waypoints = editable_route.get_ordered_track_waypoints()
    extensions: dict[str, list[dict]] = {}
    for feature in editable_route.get_features_type("dummy_branch_waypoint"):
        trigger_id = feature.get("properties", {}).get("triggerPointId")
        if trigger_id:
            extensions.setdefault(trigger_id, []).append(feature)
    bends = []
    for index, waypoint in enumerate(waypoints):
        properties = waypoint.get("properties", {})
        if index == 0 or properties.get("pointType") != UNKNOWN_LEG or not properties.get("id"):
            continue
        branch = sorted(
            extensions.get(properties["id"], []), key=lambda item: item["properties"].get("branchSequence", 0)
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
