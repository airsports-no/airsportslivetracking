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
as the route's own photos already did. Where they are public (the crews need the pictures) they follow the secrets switch
too: while the task hides secrets everybody gets the picture and its name, but not where it was taken (see
``public_photos``). The judging of the crews' photo observations follows the secrets switch: while the
task hides secrets everybody gets whether and how much an observation scored, but nothing from which the true position of
the photo can be worked out (see ``public_photo_observation`` and ``public_observation_log_items``).
"""

from __future__ import annotations

import copy
import re
from typing import Any, Iterable, Optional

from display.services.gate_results import HIDDEN_GATES
from display.utilities.coordinate_utilities import calculate_distance_lat_lon, extend_line
from display.utilities.gate_definitions import DUMMY

# The serialiser context key and the query parameter that ask for the organiser's full view.
ORGANISER_VIEW = "organiser_view"
# Serialiser context: the tracker device id for those who may change the contest even outside the organiser view
TRACKER_DEVICE_ID_FOR_MANAGERS = "tracker_device_id_for_managers"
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


def public_playing_cards(cards: Optional[list], hidden: set[str]) -> Optional[list]:
    """
    A poker hand without what would place a hidden gate: a card dealt at a hidden gate keeps its value (the hand, and
    the score it makes, stay complete and public) but not the gate nor the time it was dealt, which would tell when the
    track crossed the gate and so where it is. The map shows such a card from the start of a replay. The organiser's
    Playing cards window (the contestant's playing_cards action) has the full cards.
    """
    if not hidden or not isinstance(cards, list):
        return cards
    public = []
    for card in cards:
        if isinstance(card, dict) and (card.get("gate") in hidden or card.get("waypoint") in hidden):
            card = {**card, "time": None}
            for key in ("gate", "waypoint"):
                if key in card:
                    card[key] = None
        public.append(card)
    return public


def _is_hidden_item(item: Any, hidden: set[str]) -> bool:
    if isinstance(item, str):
        return item in hidden
    if isinstance(item, dict):
        return item.get("name") in hidden or item.get("type") in HIDDEN_GATES
    return False


# What of a waypoint next to a removed hidden gate is rebuilt from its visible neighbours: the leg to the hidden gate,
# and the gate line (and so the procedure turn, worked out from the bearings) that is square to that leg, would place it.
_LEG_FIELDS = ("distance_next", "distance_previous", "bearing_next", "bearing_from_previous")
_TURN_FIELDS = ("is_procedure_turn", "is_steep_turn")


def _is_hidden_waypoint(waypoint, hidden: set[str]) -> bool:
    return waypoint.name in hidden or waypoint.type in HIDDEN_GATES


def _next_to_removed(waypoints: list, hidden: set[str]) -> set[str]:
    """The visible gates whose previous or next gate (dummy points are not gates) is a hidden one."""
    gates = [waypoint for waypoint in waypoints if waypoint.type != DUMMY]
    names = set()
    for index, gate in enumerate(gates):
        if _is_hidden_waypoint(gate, hidden):
            continue
        neighbours = gates[max(index - 1, 0) : index] + gates[index + 1 : index + 2]
        if any(_is_hidden_waypoint(neighbour, hidden) for neighbour in neighbours):
            names.add(gate.name)
    return names


def _precision_gate_line(gates: list, index: int) -> list:
    """The gate line create_precision_route_from_waypoint_list gives the gate at index of the (non-dummy) gates."""
    from display.utilities.coordinate_utilities import create_perpendicular_line_at_end_lonlat

    gate = gates[index]
    if index == 0 or (gate.type == "isp" and index < len(gates) - 1):
        following = gates[index + 1]
        line = create_perpendicular_line_at_end_lonlat(
            following.longitude, following.latitude, gate.longitude, gate.latitude, gate.width * 1852
        )
        line.reverse()
    else:
        previous = gates[index - 1]
        line = create_perpendicular_line_at_end_lonlat(
            previous.longitude, previous.latitude, gate.longitude, gate.latitude, gate.width * 1852
        )
    return [list(reversed(line[0])), list(reversed(line[1]))]


def _corridor_gate_lines(waypoints: list, rounded_corners: bool) -> dict:
    """The gate lines create_anr_corridor_route_from_waypoint_list gives the waypoints: the corridor's miters."""
    from display.utilities.corridor_renderer import generate_corridor_polygon

    _, path_points = generate_corridor_polygon(waypoints, rounded_corners)
    points = [point for point in path_points if point.get("left_miter")]
    if len(points) != len(waypoints):
        return {}
    return {
        waypoint.name: [
            [point["left_miter"]["lat"], point["left_miter"]["lng"]],
            [point["right_miter"]["lat"], point["right_miter"]["lng"]],
        ]
        for waypoint, point in zip(waypoints, points)
    }


def _line_length_nm(line) -> float:
    return calculate_distance_lat_lon(tuple(line[0]), tuple(line[1])) / 1852


def visible_route_waypoints(
    waypoints: list,
    hidden: set[str],
    use_procedure_turns: bool = False,
    corridor: bool = False,
    rounded_corners: bool = False,
    scorecard=None,
) -> tuple[list, set[str]]:
    """
    The route's waypoints (Waypoint objects) without the hidden gates, as copies, and the names of the visible gates
    whose neighbour was removed. Those get their legs (calculate_and_update_legs, between the visible gates, dummy points
    left out), their gate line (as the route builders draw it: square to the incoming leg, or the corridor's miter) and
    their extended gate line rebuilt from their visible neighbours; every other waypoint is left as it is.
    """
    from display.utilities.route_building_utilities import (
        calculate_and_update_legs,
        calculate_extended_gate,
        correct_gate_directions_to_the_right,
    )

    if not hidden:
        return [copy.deepcopy(waypoint) for waypoint in waypoints], set()
    visible = [copy.deepcopy(waypoint) for waypoint in waypoints if not _is_hidden_waypoint(waypoint, hidden)]
    if len(visible) == len(waypoints):
        return visible, set()
    affected = _next_to_removed(waypoints, hidden)
    if not all(
        isinstance(waypoint.latitude, (int, float)) and isinstance(waypoint.longitude, (int, float))
        for waypoint in visible
    ):
        # Nothing to measure from (names only): the hidden gates are left out, the rest kept as it is
        return visible, set()
    rebuilt = [copy.deepcopy(waypoint) for waypoint in visible]
    calculate_and_update_legs(rebuilt, use_procedure_turns)
    gates = [waypoint for waypoint in rebuilt if waypoint.type != DUMMY]
    corridor_lines = _corridor_gate_lines(rebuilt, rounded_corners) if corridor else {}
    for index, gate in enumerate(gates):
        if gate.name not in affected or len(gates) < 2:
            continue
        if corridor:
            line = corridor_lines.get(gate.name)
            if line is None:
                continue
            original_length = _line_length_nm(gate.gate_line) if len(gate.gate_line or []) == 2 else None
            is_end_gate = index in (0, len(gates) - 1)
            if is_end_gate and original_length and abs(original_length - _line_length_nm(line)) > 1e-6:
                # SP and FP of a corridor task have a fixed length of their own: keep it. An interior gate keeps the
                # visible route's miter: its old length was set by the turn at the hidden gate.
                extended = extend_line(line[0], line[1], original_length - _line_length_nm(line))
                if extended:
                    line = [list(extended[0]), list(extended[1])]
            gate.gate_line = line
        else:
            gate.gate_line = _precision_gate_line(gates, index)
        correct_gate_directions_to_the_right([gate])
        if getattr(gate, "gate_line_extended", None) is not None:
            # Without the scorecard (a compiled route has no extended lines) it is left out rather than kept wrong
            gate.gate_line_extended = calculate_extended_gate(gate, scorecard) if scorecard is not None else None
    rebuilt_by_name = {waypoint.name: waypoint for waypoint in rebuilt}
    for waypoint in visible:
        if waypoint.name not in affected:
            continue
        source = rebuilt_by_name[waypoint.name]
        for field in _LEG_FIELDS + _TURN_FIELDS + ("gate_line", "gate_line_extended"):
            setattr(waypoint, field, getattr(source, field, None))
    return visible, affected


def public_waypoints(waypoints: Iterable[Any], hidden: set[str]) -> list:
    """
    Serialised waypoints (dicts, as in a compiled route) without the hidden ones; a visible gate next to a hidden one
    gets its legs, gate line and procedure turn rebuilt from its visible neighbours (see visible_route_waypoints).
    """
    waypoints = list(waypoints or [])
    if not hidden:
        return waypoints
    items = [item for item in waypoints if isinstance(item, dict)]
    if not any(_is_hidden_item(item, hidden) for item in items):
        return waypoints
    from display.flight_order_and_maps.effective_route_rendering import _serialised_waypoint_to_runtime_waypoint

    runtime = [_serialised_waypoint_to_runtime_waypoint(item) for item in items]
    visible, affected = visible_route_waypoints(runtime, hidden)
    by_name = {waypoint.name: waypoint for waypoint in visible}
    result = []
    for item in items:
        if _is_hidden_item(item, hidden):
            continue
        item = dict(item)
        if item.get("name") in affected:
            waypoint = by_name[item["name"]]
            for field in _LEG_FIELDS + _TURN_FIELDS + ("gate_line", "procedure_turn_points"):
                if field in item:
                    item[field] = getattr(waypoint, field)
        result.append(item)
    return result


def public_route_data(data: dict, route, hidden: set[str], scorecard=None) -> dict:
    """
    A serialised route (RouteSerialiser) without the hidden gates: the gates next to them rebuilt from their visible
    neighbours, the corridor drawn along the visible points and the length measured along them.
    """
    if not hidden:
        return data
    waypoints = list(route.waypoints)
    corridor = bool(data.get("corridor_polygon"))
    visible, affected = visible_route_waypoints(
        waypoints,
        hidden,
        use_procedure_turns=route.use_procedure_turns,
        corridor=corridor,
        rounded_corners=route.rounded_corners,
        scorecard=scorecard,
    )
    if len(visible) == len(waypoints):
        return data
    from display.serialisers import WaypointSerialiser

    serialised = {item.get("name"): item for item in data.get("waypoints") or []}
    data["waypoints"] = [
        WaypointSerialiser(waypoint).data if waypoint.name in affected else serialised.get(waypoint.name)
        for waypoint in visible
    ]
    data["waypoints"] = [item for item in data["waypoints"] if item is not None]
    data["number_of_wayoints"] = len(visible)
    # As Route.route_length_nm, over the visible points
    data["route_length_nm"] = (
        sum(
            calculate_distance_lat_lon((first.latitude, first.longitude), (second.latitude, second.longitude))
            for first, second in zip(visible, visible[1:])
        )
        / 1852
    )
    if corridor:
        # The corridor has a corner at every route point, the hidden ones too: the corridor of the visible route instead
        from display.utilities.corridor_renderer import generate_corridor_polygon

        data["corridor_polygon"] = generate_corridor_polygon(visible, route.rounded_corners)[0]
    return data


# The curve of a catalogue target's incoming leg (effective_route_rendering._attach_curve_controls)
_CURVE_KEYS = ("curve_control", "curve_from", "curve_start")


def public_catalogue_targets(targets: list, hidden: set[str], navigation_task) -> list:
    """The task's catalogue targets without those that only draw hidden things, while the task hides them."""
    if not hides_secrets(navigation_task):
        return targets
    result = []
    for target in targets or []:
        if (target.get("kind") or "catalogue_turnpoint") in HIDDEN_TARGET_KINDS or target.get("name") in hidden:
            continue
        if target.get("curve_from") in hidden:
            # A curve from a hidden gate would place it: the leg is drawn straight instead
            target = {key: value for key, value in target.items() if key not in _CURVE_KEYS}
        result.append(target)
    return result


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
    that are public (the others are the answer), without their positions while the task hides secrets.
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
    if hides_secrets(navigation_task):
        # Every compiled observation photo is an observation photo: none with its position
        if isinstance(result.get("observation_photos"), list):
            result["observation_photos"] = [
                without_photo_location(item) if isinstance(item, dict) else item
                for item in result["observation_photos"]
            ]
        # A turnpoint-hunt target's evidence photos (their names tell the crew what to look for there)
        if isinstance(result.get("free_targets"), list):
            result["free_targets"] = [
                {**target, "evidence": [without_photo_location(item) for item in target["evidence"]]}
                if isinstance(target, dict) and isinstance(target.get("evidence"), list)
                else target
                for target in result["free_targets"]
            ]
    return result


# What of an observation photo tells where it was taken, the answer the crews look for: its position (the photo's own,
# or the one compiled for a contestant) and the route leg it is next to. The picture, its name and its id (what the crews
# register with) stay.
PHOTO_LOCATION_FIELDS = ("latitude", "longitude", "compiled_coordinates", "coordinates", "_leg", "leg")


def without_photo_location(item: Any) -> Any:
    if not isinstance(item, dict):
        return item
    return {key: value for key, value in item.items() if key not in PHOTO_LOCATION_FIELDS}


def public_photos(items: Iterable[dict], navigation_task, observation_names: Optional[set[str]] = None) -> list:
    """
    Serialised photos (dicts with "name") as everybody may see them: while the task hides secrets the observation photos
    (those named in observation_names, by default the task's) without where they were taken. The other photos (of the
    route's visible points and the catalogue turnpoints) are where everybody sees those points anyway.
    """
    items = list(items or [])
    if not hides_secrets(navigation_task):
        return items
    if observation_names is None:
        from display.services.photo_management import get_observation_photo_names

        observation_names = get_observation_photo_names(navigation_task)
    return [
        without_photo_location(item) if isinstance(item, dict) and item.get("name") in observation_names else item
        for item in items
    ]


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


# What of a crew's photo observation everybody may see while the task hides secrets: which photo was marked, when and
# where (the crew's own mark, where its public track was at that time), and how it scored. Not the photo's true position
# projected onto the track (photo_projected_*), the error along the track (error_m, error_mm: with the mark it places the
# photo), the mark projected onto the track (projected_*: it lies on the route, hidden legs too, and on the photo when
# the mark is on target) or the map scale.
PUBLIC_PHOTO_OBSERVATION_FIELDS = (
    "id",
    "contestant",
    "photo",
    "photo_name",
    "time",
    "latitude",
    "longitude",
    "scored",
    "status",
    "score_fraction",
    "points",
)
# The error in the text of an observation's score log entry and track annotation
# (photo_observations._describe and finalize_photo_observations): "Observation A: 1.2 mm from the target (score 1)"
_OBSERVATION_ERROR_TEXT = re.compile(r"-?\d+(?:\.\d+)? mm from the target")
_OBSERVATION_TEXT_FIELDS = ("message", "string")


def public_photo_observation(observation: dict, navigation_task) -> dict:
    """A serialised photo observation as everybody may see it: without the answer while the task hides secrets."""
    if not hides_secrets(navigation_task) or not isinstance(observation, dict):
        return observation
    return {key: value for key, value in observation.items() if key in PUBLIC_PHOTO_OBSERVATION_FIELDS}


def public_photo_observations(observations: Iterable[dict], navigation_task) -> list:
    return [public_photo_observation(observation, navigation_task) for observation in observations or []]


def public_observation_text(gate: Optional[str], text: Optional[str], navigation_task) -> Optional[str]:
    """The text of a score log entry or track annotation without an observation's error while the task hides secrets."""
    if not isinstance(text, str) or not hides_secrets(navigation_task):
        return text
    from display.services.photo_observations import OBSERVATION_GATE_PREFIX

    if not str(gate or "").startswith(OBSERVATION_GATE_PREFIX):
        return text
    return _OBSERVATION_ERROR_TEXT.sub("marked", text)


def public_observation_log_items(items: Optional[list], navigation_task) -> Optional[list]:
    """
    Serialised score log entries or track annotations (dicts with "gate" and "message") as everybody may see them while
    the task hides secrets: an observation's error along the track is left out of its text ("Observation A: marked
    (score 1)"), and the annotation of a photo that was not marked, which sits on the photo itself, is left out (its
    score log entry says that it was missed). Everything else is returned as it is.
    """
    if not items or not hides_secrets(navigation_task):
        return items
    from display.services.photo_observations import NOT_MARKED, OBSERVATION_GATE_PREFIX

    result = []
    for item in items:
        if not isinstance(item, dict) or not str(item.get("gate") or "").startswith(OBSERVATION_GATE_PREFIX):
            result.append(item)
            continue
        # The text of a miss ends with it ("OBS A: 100.0 points Observation A: not marked"); a marked photo's text ends
        # with its result, whatever the photo is called
        if "latitude" in item and str(item.get("message") or "").endswith(f": {NOT_MARKED}"):
            continue
        item = dict(item)
        for key in _OBSERVATION_TEXT_FIELDS:
            if key in item:
                item[key] = public_observation_text(item["gate"], item[key], navigation_task)
        result.append(item)
    return result
