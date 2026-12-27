import datetime
from collections import OrderedDict
from typing import Optional

from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints
from display.services.catalogue_gate_quality import hidden_gates_are_timed
from display.utilities.gate_definitions import CIRCLE_CENTER, DUMMY, SECRETPOINT, UNKNOWN_LEG
from display.utilities.task_types import stored_task_type

# Route points that are never crossed as gates.
NOT_GATES = {DUMMY, CIRCLE_CENTER, "route_to_sp", "route_from_fp"}
# Gates whose place the contestant is not told about: the map hides them unless the task shows secrets.
HIDDEN_GATES = {SECRETPOINT, UNKNOWN_LEG}
# Entries logged on a gate, with a planned and an actual time, that are not the gate's own result: the turnpoint hunt's
# sequence bonus (logged on the last gate at the end of the flight), its maximum duration and 2.B2's fuel endurance
# (timed against their deadline). They are not the gate's points nor its offset: the live map shows them apart (the
# same list is in the map's utils/gateEntries.ts). The score types are display.calculators.gate_calculator's.
NOT_GATE_RESULT_SCORE_TYPES = frozenset(
    {
        "turnpoint_hunt_sequence_bonus",
        "turnpoint_hunt_maximum_duration_exceeded",
        "limited_fuel_deadline_exceeded",
    }
)


def is_gate_result_entry(entry) -> bool:
    """The entry is a gate's own timing result: it has the gate's planned and actual time and is about the gate."""
    return bool(entry.planned and entry.actual) and getattr(entry, "score_type", "") not in NOT_GATE_RESULT_SCORE_TYPES


# The rehydrated waypoints of a contestant's compiled route, which the live scoring sends gate results for after every
# score log entry. They only change with the contestant's task configuration, so they are kept per configuration
# version (its id and updated_at), most recently used last. Read only: callers must not change the waypoints. A route
# in the legacy names-only format is rebuilt every time, but without the legs' distances and bearings, which no caller
# here reads (they ask which gates there are, of what type and with what checks).
_WAYPOINT_CACHE_SIZE = 256
_waypoint_cache: "OrderedDict[tuple, list]" = OrderedDict()


def effective_waypoints_for(contestant) -> list:
    """The contestant's effective route gates for reading (name, type, checks), from the cache while their configuration
    is unchanged. The legs' distances and bearings of a legacy names-only route are not recomputed: do not read them."""
    config = getattr(contestant, "contestanttaskconfiguration", None)
    payload = getattr(config, "compiled_effective_route_payload", None) if config is not None else None
    compiled = payload.get("effective_waypoints") if isinstance(payload, dict) and config.is_valid is True else None
    if not isinstance(compiled, list) or not compiled:
        # No compiled route to key on (the route itself, or the legacy names-only format).
        return get_effective_route_waypoints(
            contestant.navigation_task, contestant=contestant, include_contestant_declarations=True, leg_geometry=False
        )
    key = (config.pk, config.updated_at)
    waypoints = _waypoint_cache.get(key)
    if waypoints is None:
        waypoints = get_effective_route_waypoints(
            contestant.navigation_task, contestant=contestant, include_contestant_declarations=True
        )
        _waypoint_cache[key] = waypoints
        while len(_waypoint_cache) > _WAYPOINT_CACHE_SIZE:
            _waypoint_cache.popitem(last=False)
    else:
        _waypoint_cache.move_to_end(key)
    return waypoints


def _as_datetime(value) -> Optional[datetime.datetime]:
    if value is None or isinstance(value, datetime.datetime):
        return value
    return datetime.datetime.fromisoformat(value)


def gate_results_for(contestant) -> list[dict]:
    """
    Each gate of the contestant's route in order with how it went, for the live map's flight list, gates table and
    replay: the planned (required) time and the offset (seconds, positive is late) at a gate whose time scores, the
    actual crossing time (ActualGateTime, recorded by the orchestrator), whether it was missed, and the points of its
    timing result or of missing it. Secret and unknown-leg gates are included and marked while the task shows secrets
    (so the viewer's own switch can hide them at once); a task that keeps them hidden never sends them at all.
    """
    show_secrets = contestant.navigation_task.display_secrets
    # A hidden gate of 2.A1 has a time check but its time never scores: it has no required time and no offset to show.
    hidden_gates_timed = hidden_gates_are_timed(stored_task_type(contestant.navigation_task))
    waypoints = effective_waypoints_for(contestant)
    planned = contestant.gate_times
    actual = contestant.gate_times_actual
    entries_by_gate: dict[str, list] = {}
    for entry in contestant.scorelogentry_set.order_by("time"):
        entries_by_gate.setdefault(entry.gate, []).append(entry)

    results = []
    for waypoint in waypoints:
        if waypoint.type in NOT_GATES or getattr(waypoint, "on_curved_segment", False):
            continue
        if waypoint.type in HIDDEN_GATES and not show_secrets:
            continue
        entries = entries_by_gate.get(waypoint.name, [])
        # The gate's own timing result carries its planned and actual time; a miss is logged as "missing gate", or as
        # "missed ..." where the miss itself scores nothing (a gate missed while outside the corridor).
        timings = [e for e in entries if is_gate_result_entry(e)]
        # The latest: the actual time reported is the last crossing (gate_times_actual), and the offset must be its.
        timing = timings[-1] if timings else None
        miss = next((e for e in entries if e.message.startswith(("missing gate", "missed"))), None)
        planned_time = _as_datetime(planned.get(waypoint.name))
        actual_time = actual.get(waypoint.name)
        # The timing result's own times where there is one: with an adaptive start the crossing sets the start minute,
        # so the starting point's result is 0 s whatever the plan said before.
        time_check = bool(waypoint.time_check) and (waypoint.type != SECRETPOINT or hidden_gates_timed)
        if not time_check:
            offset = None
        elif timing:
            offset = round((timing.actual - timing.planned).total_seconds())
        elif actual_time and planned_time:
            offset = round((actual_time - planned_time).total_seconds())
        else:
            offset = None
        results.append(
            {
                "gate": waypoint.name,
                "type": waypoint.type,
                "time_check": time_check,
                "hidden": waypoint.type in HIDDEN_GATES,
                # The required time: none at a gate whose time does not score (a gate without a time check, a 2.A1
                # hidden gate), where the plan's time is no requirement. The schedule stays in the contestant's gate_times.
                "planned": planned_time.isoformat() if planned_time and time_check else None,
                "actual": actual_time.isoformat() if actual_time else None,
                "offset_seconds": offset,
                "missed": actual_time is None and miss is not None,
                "points": sum(e.points for e in timings) if timings else (miss.points if miss else 0),
            }
        )
    return results
