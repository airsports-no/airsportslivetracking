"""
What of a task's route everybody may see, for every response and websocket message that is not the organiser's own.

A task that keeps its secret and unknown-leg gates hidden (``NavigationTask.display_secrets`` off) must not let anything
about them leave the server: their names, positions, times or the legs that run through them. The live map used to get
the whole route and hide these gates itself; now the public payloads leave them out, for every viewer alike (they are
cached by the CDN, which does not know who asks). The rule is the one the map applied and that ``gate_results_for`` and
``websocket_channels.hidden_gate_names`` already apply: a gate of a type in ``HIDDEN_GATES`` is hidden while the task does
not show secrets, and shown (marked, for the viewer's own switch) once it does.

Organisers get everything from the same endpoints with ``?organiser_view=true``, which is honoured only for those who may
change the contest (see ``organiser_view_requested``); those answers are private and never cached by the CDN.

The observation photos of a compiled route follow the photo rule instead (``photo_management.get_public_photo_names``),
as the route's own photos already did.
"""

from __future__ import annotations

import copy
from typing import Any, Iterable, Optional

from display.services.gate_results import HIDDEN_GATES
from display.utilities.coordinate_utilities import calculate_bearing, calculate_distance_lat_lon

# The serialiser context key and the query parameter that ask for the organiser's full view.
ORGANISER_VIEW = "organiser_view"
_TRUE_VALUES = {"1", "true", "yes", "on"}

# Parts of a compiled route payload that only describe hidden things: left out while the task hides them.
HIDDEN_PAYLOAD_KEYS = {
    "hidden_gates",
    "unknown_legs_hidden_gates",
    "unknown_leg_connectors",
    "hidden_gate_names",
    "unknown_leg_names",
    "compiled_auxiliary_paths",
}
# Catalogue targets that only exist to draw hidden things (the map leaves them out while secrets are hidden).
HIDDEN_TARGET_KINDS = {"hidden_gate", "unknown_leg_trigger", "unknown_leg_connector_end"}
# Live state that names the gate last passed: it would tell when a hidden gate was crossed, and so where it is.
TRACK_GATE_FIELDS = (
    "current_leg",
    "last_gate",
    "last_gate_time_offset",
    "last_timed_gate",
    "last_timed_gate_time_offset",
)


def hides_secrets(navigation_task) -> bool:
    return not navigation_task.display_secrets


def organiser_view_requested(request, contest) -> bool:
    """
    Whether this request gets the organiser's full view (hidden gates, tracker device ids): only for someone who may
    change the contest, and for a read only when asked for with ?organiser_view=true (so the ordinary payload is the same
    for everybody). A change (POST, PUT, PATCH) is already restricted to those who may change the contest.
    """
    if request is None or contest is None:
        return False
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    if request.method in ("GET", "HEAD", "OPTIONS"):
        value = str(request.query_params.get(ORGANISER_VIEW, "") if hasattr(request, "query_params") else "")
        if value.lower() not in _TRUE_VALUES:
            return False
    return bool(user.is_superuser or user.has_perm("display.change_contest", contest))


def is_organiser_view(context: Optional[dict]) -> bool:
    return bool((context or {}).get(ORGANISER_VIEW))


def task_hidden_names(navigation_task) -> set[str]:
    """
    The names of the task's hidden gates, while it hides them: the route's secret and unknown-leg points and the hidden
    gates of its compiled task. Empty when the task shows secrets. Kept on the instance for the rest of the request.
    """
    if not hides_secrets(navigation_task):
        return set()
    cached = getattr(navigation_task, "_hidden_route_names", None)
    if cached is not None:
        return cached
    route = getattr(navigation_task, "route", None)
    names = {
        waypoint.name
        for waypoint in (route.waypoints if route else [])
        if getattr(waypoint, "type", None) in HIDDEN_GATES
    }
    compiled_task = getattr(navigation_task, "compilednavigationtask", None)
    compiled_payload = getattr(compiled_task, "compiled_payload", None) or {}
    if compiled_task is not None:
        primitives = compiled_task.get_compiled_primitives() or {}
        for kind in ("hidden_gate", "unknown_leg"):
            names.update(name for name in primitives.get(kind, []) or [] if isinstance(name, str))
    for gate in compiled_payload.get("unknown_legs_hidden_gates", []) or []:
        if isinstance(gate, dict) and gate.get("name"):
            names.add(gate["name"])
    navigation_task._hidden_route_names = names
    return names


def contestant_hidden_names(contestant) -> set[str]:
    """
    The hidden gates of the contestant's route while the task hides them: the task's, and the gates of a hidden type in
    the contestant's compiled route (the same gates websocket_channels.hidden_gate_names finds, read from the compiled
    route without rebuilding it). Empty when the task shows secrets.
    """
    if not hides_secrets(contestant.navigation_task):
        return set()
    names = task_hidden_names(contestant.navigation_task)
    config = getattr(contestant, "contestanttaskconfiguration", None)
    payload = getattr(config, "compiled_effective_route_payload", None) if config is not None else None
    effective = payload.get("effective_waypoints") if isinstance(payload, dict) else None
    if isinstance(effective, list):
        own = {
            item["name"]
            for item in effective
            if isinstance(item, dict) and item.get("type") in HIDDEN_GATES and item.get("name")
        }
        if own - names:
            return names | own
    return names


def public_gate_times(gate_times: Optional[dict], hidden: set[str]) -> Optional[dict]:
    if not hidden or not isinstance(gate_times, dict):
        return gate_times
    return {gate: value for gate, value in gate_times.items() if gate not in hidden}


def _is_hidden_item(item: Any, hidden: set[str]) -> bool:
    if isinstance(item, str):
        return item in hidden
    if isinstance(item, dict):
        return item.get("name") in hidden or item.get("type") in HIDDEN_GATES
    return False


def public_waypoints(waypoints: Iterable[Any], hidden: set[str]) -> list:
    """
    The waypoints (serialised dicts) without the hidden ones. A visible waypoint next to a hidden one gets the distance
    and bearing of the leg to its visible neighbour instead: the leg to the hidden gate would place it.
    """
    waypoints = list(waypoints or [])
    if not hidden:
        return waypoints
    visible = [(index, dict(item)) for index, item in enumerate(waypoints) if not _is_hidden_item(item, hidden)]
    if len(visible) == len(waypoints):
        return [item for _, item in visible]
    for (current_index, current), (following_index, following) in zip(visible, visible[1:]):
        if following_index - current_index == 1:
            continue
        if not all(
            isinstance(point.get(key), (int, float))
            for point in (current, following)
            for key in ("latitude", "longitude")
        ):
            continue
        start = (current["latitude"], current["longitude"])
        end = (following["latitude"], following["longitude"])
        distance = calculate_distance_lat_lon(start, end)
        bearing = calculate_bearing(start, end)
        if "distance_next" in current:
            current["distance_next"] = distance
        if "bearing_next" in current:
            current["bearing_next"] = bearing
        if "distance_previous" in following:
            following["distance_previous"] = distance
        if "bearing_from_previous" in following:
            following["bearing_from_previous"] = bearing
    return [item for _, item in visible]


def public_route_data(data: dict, route, hidden: set[str]) -> dict:
    """A serialised route (RouteSerialiser) without the hidden gates, and with a corridor drawn along the visible ones."""
    if not hidden:
        return data
    waypoints = data.get("waypoints") or []
    visible = public_waypoints(waypoints, hidden)
    if len(visible) == len(waypoints):
        return data
    data["waypoints"] = visible
    data["number_of_wayoints"] = len(visible)
    if data.get("corridor_polygon"):
        # The corridor has a corner at every route point, the hidden ones too: the corridor of the visible route instead
        from display.utilities.corridor_renderer import generate_corridor_polygon

        visible_names = {item.get("name") for item in visible}
        route_points = [waypoint for waypoint in route.waypoints if waypoint.name in visible_names]
        data["corridor_polygon"] = generate_corridor_polygon(route_points, route.rounded_corners)[0]
    return data


def public_catalogue_targets(targets: list, hidden: set[str], navigation_task) -> list:
    """The task's catalogue targets without those that only draw hidden things, while the task hides them."""
    if not hides_secrets(navigation_task):
        return targets
    return [
        target
        for target in targets or []
        if (target.get("kind") or "catalogue_turnpoint") not in HIDDEN_TARGET_KINDS and target.get("name") not in hidden
    ]


def _without_hidden(value: Any, hidden: set[str]) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key in hidden or key in HIDDEN_PAYLOAD_KEYS:
                continue
            if key == "effective_waypoints" and isinstance(item, list):
                result[key] = public_waypoints(item, hidden)
                continue
            result[key] = _without_hidden(item, hidden)
        return result
    if isinstance(value, list):
        return [_without_hidden(item, hidden) for item in value if not _is_hidden_item(item, hidden)]
    return value


def public_compiled_payload(payload: Optional[dict], hidden: set[str], navigation_task) -> dict:
    """
    A contestant's compiled route payload as everybody may see it: while the task hides secrets without its hidden gates
    (by name or type, wherever they appear) and the parts that only describe them; and with only the observation photos
    that are public (the others are the answer).
    """
    if not isinstance(payload, dict):
        return payload or {}
    result = _without_hidden(payload, hidden) if hides_secrets(navigation_task) else copy.copy(payload)
    if isinstance(result.get("observation_photos"), list) and result["observation_photos"]:
        from display.services.photo_management import get_public_photo_names

        public_names = get_public_photo_names(navigation_task)
        result["observation_photos"] = [
            item for item in result["observation_photos"] if isinstance(item, dict) and item.get("name") in public_names
        ]
    return result


def public_declaration_payload(payload: Optional[dict], hidden: set[str]) -> Optional[dict]:
    """A declaration without anything about hidden gates (older declarations asked for their times)."""
    if not hidden or not isinstance(payload, dict):
        return payload
    return _without_hidden(payload, hidden)


def public_track_fields(track: Optional[dict], navigation_task) -> Optional[dict]:
    """
    A contestant's live track state without the gate last passed while the task hides secrets: it changes the moment a
    hidden gate is crossed. Always empty then (not only at a hidden gate), so that its change tells nothing.
    """
    if not isinstance(track, dict) or not hides_secrets(navigation_task):
        return track
    track = dict(track)
    for key in TRACK_GATE_FIELDS:
        if key in track:
            track[key] = None
    return track
