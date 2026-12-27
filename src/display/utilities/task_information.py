from __future__ import annotations

from typing import Any

from display.utilities.task_types import (
    ANR_CATALOGUE,
    CIRCLE,
    CONTRACT_NAVIGATION_TIME_CONTROLS,
    CURVE_NAVIGATION_TIME_ESTIMATION,
    DURATION,
    KNOWN_CIRCUIT,
    LEGACY_AIRSPORTS,
    LEGACY_AIRSPORT_CHALLENGE,
    LEGACY_ANR_CORRIDOR,
    LEGACY_LANDING,
    LEGACY_POKER,
    LEGACY_PRECISION,
    LIMITED_FUEL_TURNPOINT_HUNT,
    PRECISION_NAVIGATION,
    TURNPOINT_HUNT,
    UNKNOWN_LEGS,
)
from display.utilities.cima_scoring_config import CimaScoringConfig
from display.utilities.task_types import AIRSPORTS, AIRSPORT_CHALLENGE, ANR_CORRIDOR, LANDING, POKER, PRECISION
from display.utilities.task_types import find_task_type_for, stored_task_type


FAMILY_DISPLAY_NAMES = {
    PRECISION: "Precision navigation",
    ANR_CORRIDOR: "ANR corridor",
    AIRSPORTS: "Air Sports Race",
    AIRSPORT_CHALLENGE: "Air Sports Challenge",
    POKER: "Poker run",
    LANDING: "Landing",
}


def _clean_lines(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line and line.strip()]


def _format_float(value: Any, decimals: int = 0) -> str:
    try:
        return f"{float(value):.{decimals}f}"
    except (TypeError, ValueError):
        return str(value)


def _maximum_is_active(rate: Any, maximum: Any) -> bool:
    """
    Whether a scorecard maximum bounds the score, as GateScoreValue.calculate_score and Scorecard.calculate_penalty_zone_score
    apply it: a positive maximum caps a positive rate (min), a negative maximum floors a negative rate (max, e.g. the bonus
    points of a poker run), and zero is no maximum. A maximum of the other sign than the rate (including the -1 sentinel)
    never bites.
    """
    try:
        return float(rate) * float(maximum) > 0
    except (TypeError, ValueError):
        return False


def _maximum_phrase(rate: Any, maximum: Any) -> str:
    """The maximum of a per-second penalty as it reads in a sentence."""
    if not _maximum_is_active(rate, maximum):
        return "no maximum"
    return f"a maximum of {_format_float(maximum)} points"


def _penalty_zone_cap_sentence(scorecard) -> str:
    if _maximum_is_active(scorecard.penalty_zone_penalty_per_second, scorecard.penalty_zone_maximum):
        return f" Each penalty zone is capped at {_format_float(scorecard.penalty_zone_maximum)} points."
    return " A penalty zone has no maximum penalty."


def _number(value: Any) -> str:
    """A setting as it reads in a sentence: 20 not 20.0, 2.5 as 2.5."""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _backtracking_line(navigation_task) -> str:
    """The backtracking penalty of a catalogue task that has a percentage, from the scorecard (50% by default)."""
    # Imported here: display.services.task_scoring needs the models, which import this module
    from display.services.task_scoring import backtracking_penalty_percentage_for

    percentage = backtracking_penalty_percentage_for(navigation_task.scorecard, stored_task_type(navigation_task))
    if not percentage:
        return f"Backtracking costs {_number(navigation_task.scorecard.backtracking_penalty)} points."
    return f"Backtracking is a {_number(percentage)}% penalty."


def _backtracking_override(navigation_task) -> list[str]:
    """
    When a deviation counts as backtracking and what it costs, from the scorecard: a percentage of the task score for
    each backtrack where the task type has one (2.A1-2.A5: 50%), otherwise the scorecard's flat points. Nothing for a
    task type that does not detect backtracking (2.A6, 2.A7, 2.B2, 2.B3).
    """
    from display.services.task_scoring import backtracking_penalty_percentage_for

    scorecard = navigation_task.scorecard
    if getattr(scorecard, "backtracking_penalty", None) is None:
        return []
    definition = find_task_type_for(navigation_task)
    if definition is not None and not definition.has_backtracking_detection:
        return []
    percentage = backtracking_penalty_percentage_for(scorecard, definition) if definition is not None else 0.0
    penalty = (
        f"a penalty of {_number(percentage)}% of the task score for each backtrack"
        if percentage
        else f"{_format_float(scorecard.backtracking_penalty)} points"
    )
    return [
        "Backtracking currently penalises deviations beyond "
        f"{_format_float(scorecard.backtracking_bearing_difference)}° for more than "
        f"{_format_float(scorecard.backtracking_grace_time_seconds)} s with {penalty}."
    ]


def task_type_display_name(navigation_task) -> str:
    """
    The task type as the flight order names it: the task type's own name ("2.A4 Navigation over a known circuit"), the
    family's for a task without a known task type.
    """
    definition = find_task_type_for(navigation_task)
    if definition is not None:
        return definition.display_name
    family = navigation_task.coarse_task_family
    return FAMILY_DISPLAY_NAMES.get(family, family or "")


def _hunt_timing_line(navigation_task) -> str:
    config = CimaScoringConfig.from_scorecard(navigation_task.scorecard)
    return (
        f"Compulsory timing gates currently use a tolerance of {_number(config.compulsory_timing_tolerance_seconds)} "
        f"seconds, beyond which each second costs {_number(config.compulsory_timing_penalty_per_second)} points of the "
        f"{_number(config.turnpoint_hunt_time_gate_value)} each gate is worth."
    )


def _maximum_duration_override(navigation_task) -> list[str]:
    """The maximum task duration of a hunt and what each second over it costs, from the scorecard."""
    config = CimaScoringConfig.from_scorecard(navigation_task.scorecard)
    if config.maximum_task_duration_minutes is None:
        return []
    return [
        f"Configured maximum task duration is {_number(config.maximum_task_duration_minutes)} minutes with "
        f"{_number(config.maximum_task_duration_penalty)} points/second overtime penalty."
    ]


def _auxiliary_route_paths(navigation_task, contestant=None) -> tuple[bool, bool]:
    """
    Whether the task has a route to SP and a route from FP to fly. Only 2.A8 checks them, and only when the route has
    them (the route editor cannot draw them), so the rules must not tell the pilot to fly paths that are not checked.

    The scorer (AnrCorridorCalculator._build_auxiliary_polygon) reads the paths from the contestant's valid compiled
    configuration, so for a contestant who has one the rules follow that; the task's editable route is only the fallback
    for a contestant without one, and for the task's own information.
    """
    configuration = getattr(contestant, "contestanttaskconfiguration", None) if contestant is not None else None
    if configuration is not None and configuration.is_valid:
        compiled = (configuration.compiled_effective_route_payload or {}).get("compiled_auxiliary_paths", {}) or {}

        def scored(key: str) -> bool:
            paths = compiled.get(key) or []
            return bool(paths) and len(paths[0]) >= 2

        return scored("route_to_sp_path"), scored("route_from_fp_path")
    editable_route = getattr(navigation_task, "editable_route", None)
    if editable_route is None or not editable_route.route:
        return False, False
    return bool(editable_route.get_route_to_sp_paths()), bool(editable_route.get_route_from_fp_paths())


def _catalogue_anr_scoring_lines(navigation_task, contestant=None) -> list[str]:
    """2.A8 in words, with the numbers of the task's scorecard and of the task type (initial Q, scale, gate width)."""
    from display.services.task_scoring import scoring_parameters

    scorecard = navigation_task.scorecard
    definition = stored_task_type(navigation_task)
    task_value = scoring_parameters(navigation_task).task_value
    reference = definition.absolute_reference or definition.fixed_quality or task_value
    gate_width = _number(definition.start_finish_gate_width_nm or 0.6)
    route_checks = {
        (True, True): "route-to-SP / route-from-FP violations, ",
        (True, False): "route-to-SP violations, ",
        (False, True): "route-from-FP violations, ",
        (False, False): "",
    }[_auxiliary_route_paths(navigation_task, contestant)]
    lines = [
        f"Competitors start with {_number(definition.fixed_quality or reference)} points on the catalogue's own scale; "
        f"penalties are subtracted for corridor deviations, timing errors, start/take-off issues, {route_checks}and backtracking/circling.",
        f"SP and FP each use a {gate_width} NM gate unless specifically briefed otherwise.",
    ]
    try:
        lines.append(
            f"Timing penalties at SP and FP apply after ±{_number(scorecard.get_graceperiod_after_for_gate_type('sp'))} "
            f"second(s) with {_number(scorecard.get_penalty_per_second_for_gate_type('sp'))} points per full second, with "
            f"{_maximum_phrase(scorecard.get_penalty_per_second_for_gate_type('sp'), scorecard.get_maximum_timing_penalty_for_gate_type('sp'))} per gate."
        )
        lines.append(
            f"SP and FP must be crossed within their {gate_width} NM gate; a crossing beside it counts as not crossed and "
            f"costs {_number(scorecard.get_missed_penalty_for_gate_type('sp'))} points."
        )
        lines.append(
            "Taking off before the given time or more than 60 seconds after it costs "
            f"{_number(scorecard.get_maximum_timing_penalty_for_gate_type('to'))} points."
        )
    except Exception:
        pass
    lines.append(
        "Route compliance outside the corridor is accumulated according to the configured corridor grace time and penalty rate."
    )
    lines.append(
        f"The catalogue then scales that 0-{_number(reference)} total onto the task value (0-{_number(task_value)}) for "
        "the officially displayed score, so it stays comparable with every other task type."
    )
    return lines


def _precision_family_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    overrides = []
    try:
        overrides.append(
            "Timed gates currently score "
            f"{_format_float(scorecard.get_penalty_per_second_for_gate_type('tp'))} point(s) per second "
            f"after {_format_float(scorecard.get_graceperiod_after_for_gate_type('tp'))} s grace, "
            f"with {_maximum_phrase(scorecard.get_penalty_per_second_for_gate_type('tp'), scorecard.get_maximum_timing_penalty_for_gate_type('tp'))} and "
            f"missed-gate penalty {_format_float(scorecard.get_missed_penalty_for_gate_type('tp'))}."
        )
    except Exception:
        pass
    overrides.extend(_backtracking_override(navigation_task))
    overrides.extend(_procedure_turn_line(navigation_task))
    return _clean_lines(overrides)


def _contestant_visible_gates(navigation_task) -> list:
    """
    The route's gates as the contestant is told about them: no dummy points, and no secret or unknown-leg gates while
    the task hides them. Then it is the public route of display.services.hidden_route_data (visible_route_waypoints),
    whose gates next to a hidden one have their legs and procedure turns recomputed from their visible neighbours. The
    flight order is handed to the contestant, so nothing about a hidden gate may show in it.
    """
    # Imported here: display.services needs the models, which import this module
    from display.services.gate_results import HIDDEN_GATES, NOT_GATES
    from display.services.hidden_route_data import hides_secrets, task_hidden_names, visible_route_waypoints

    route = getattr(navigation_task, "route", None)
    if route is None:
        return []
    waypoints = list(route.waypoints)
    if hides_secrets(navigation_task):
        waypoints, _ = visible_route_waypoints(
            waypoints, task_hidden_names(navigation_task), use_procedure_turns=route.use_procedure_turns
        )
        # Also where the route has no coordinates to rebuild from (visible_route_waypoints then only leaves them out)
        waypoints = [waypoint for waypoint in waypoints if waypoint.type not in HIDDEN_GATES]
    return [waypoint for waypoint in waypoints if waypoint.type not in NOT_GATES]


def _procedure_turn_line(navigation_task) -> list[str]:
    """
    The procedure turn penalty, when the route has procedure turns the contestant knows of. A procedure turn is scored
    at a gate that is not secret (BacktrackingAndProcedureTurnsCalculator), with the penalty of that gate's type.
    """
    from display.utilities.gate_definitions import SECRETPOINT

    definition = getattr(navigation_task, "subtype_definition", None)
    if definition is not None and not definition.has_backtracking_detection:
        return []
    gate_types = {
        waypoint.type
        for waypoint in _contestant_visible_gates(navigation_task)
        if getattr(waypoint, "is_procedure_turn", False) and waypoint.type != SECRETPOINT
    }
    if not gate_types:
        return []
    try:
        penalties = sorted(
            {navigation_task.scorecard.get_procedure_turn_penalty_for_gate_type(gate_type) for gate_type in gate_types}
        )
    except Exception:
        return []
    if len(penalties) == 1:
        penalty_text = f"{_format_float(penalties[0])} points"
    else:
        penalty_text = f"between {_format_float(penalties[0])} and {_format_float(penalties[-1])} points"
    return [
        "The route has procedure turns - not flying a procedure turn correctly currently gives a penalty of "
        f"{penalty_text}."
    ]


def _anr_family_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    route = navigation_task.route
    overrides = [
        f"Corridor width is currently {_format_float(route.corridor_width, 2)} NM.",
        "Leaving the corridor is currently scored after "
        f"{_format_float(scorecard.corridor_grace_time)} s grace at "
        f"{_format_float(scorecard.corridor_outside_penalty)} point(s) per second.",
    ]
    if getattr(scorecard, "corridor_maximum_penalty", -1) > 0:
        per_leg_text = " per leg" if getattr(scorecard, "corridor_maximum_penalty_is_per_leg", False) else ""
        overrides.append(
            f"Maximum corridor penalty is {_format_float(scorecard.corridor_maximum_penalty)} points{per_leg_text}."
        )
    return _clean_lines(overrides)


def _gate_width_range_line(navigation_task) -> list[str]:
    widths = [waypoint.width for waypoint in _contestant_visible_gates(navigation_task)]
    if not widths:
        return []
    low, high = min(widths), max(widths)
    if low == high:
        return [f"Gate width is currently {_format_float(low, 2)} NM."]
    return [f"Gate width currently ranges between {_format_float(low, 2)} and {_format_float(high, 2)} NM."]


def _takeoff_landing_gate_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    route = navigation_task.route
    overrides = []
    if route.takeoff_gates:
        try:
            penalty = scorecard.get_maximum_timing_penalty_for_gate_type("to")
            if penalty > 0:
                overrides.append(
                    "The route has a takeoff gate - crossing it before the takeoff time or more than one "
                    f"minute after currently gives a penalty of {_format_float(penalty)} points."
                )
        except Exception:
            pass
    if route.landing_gates:
        try:
            penalty = scorecard.get_maximum_timing_penalty_for_gate_type("ldg")
            if penalty > 0:
                overrides.append(
                    "The route has a landing gate - not crossing it by the contestant's finish time currently "
                    f"gives a penalty of {_format_float(penalty)} points."
                )
        except Exception:
            pass
    return overrides


def _legacy_precision_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    overrides = list(_precision_family_overrides(navigation_task))
    overrides.extend(_gate_width_range_line(navigation_task))
    try:
        overrides.append(
            "Crossing the extended starting line "
            f"({_format_float(scorecard.get_extended_gate_width_for_gate_type('sp'), 2)} NM wide) backwards "
            f"currently gives a penalty of {_format_float(scorecard.get_bad_crossing_extended_gate_penalty_for_gate_type('sp'))} points."
        )
    except Exception:
        pass
    overrides.extend(_takeoff_landing_gate_overrides(navigation_task))
    return _clean_lines(overrides)


def _legacy_anr_corridor_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    overrides = list(_anr_family_overrides(navigation_task))
    for gate_type, gate_name in (("sp", "starting point"), ("fp", "finish point")):
        try:
            overrides.append(
                f"Missing the {gate_name} currently gives a penalty of "
                f"{_format_float(scorecard.get_missed_penalty_for_gate_type(gate_type))} points; crossing it more than "
                f"{_format_float(scorecard.get_graceperiod_before_for_gate_type(gate_type))} s early or "
                f"{_format_float(scorecard.get_graceperiod_after_for_gate_type(gate_type))} s late currently gives "
                f"{_format_float(scorecard.get_penalty_per_second_for_gate_type(gate_type))} point(s) per additional second, "
                f"with {_maximum_phrase(scorecard.get_penalty_per_second_for_gate_type(gate_type), scorecard.get_maximum_timing_penalty_for_gate_type(gate_type))}."
            )
        except Exception:
            pass
    overrides.extend(_takeoff_landing_gate_overrides(navigation_task))
    return _clean_lines(overrides)


def _legacy_airsports_family_overrides(navigation_task) -> list[str]:
    scorecard = navigation_task.scorecard
    overrides = _gate_width_range_line(navigation_task)
    overrides.append(
        "Leaving the corridor currently gives a penalty of "
        f"{_format_float(scorecard.corridor_outside_penalty)} point(s) per second beyond the first "
        f"{_format_float(scorecard.corridor_grace_time)} s grace."
    )
    if getattr(scorecard, "corridor_maximum_penalty", -1) > 0:
        per_leg_text = " per leg" if getattr(scorecard, "corridor_maximum_penalty_is_per_leg", False) else ""
        overrides.append(
            f"Maximum corridor penalty is {_format_float(scorecard.corridor_maximum_penalty)} points{per_leg_text}."
        )
    overrides.append(
        "Entering a prohibited zone currently gives a one-off penalty of "
        f"{_format_float(scorecard.prohibited_zone_penalty)} points; a penalty zone gives "
        f"{_format_float(scorecard.penalty_zone_penalty_per_second)} point(s) per second beyond the first "
        f"{_format_float(scorecard.penalty_zone_grace_time)} s grace."
        + _penalty_zone_cap_sentence(scorecard)
    )
    for gate_type, gate_name in (("tp", "Regular gates"), ("secret", "Secret gates")):
        try:
            overrides.append(
                f"{gate_name} currently score "
                f"{_format_float(scorecard.get_penalty_per_second_for_gate_type(gate_type))} point(s) per second "
                f"after {_format_float(scorecard.get_graceperiod_after_for_gate_type(gate_type))} s grace, with "
                f"{_maximum_phrase(scorecard.get_penalty_per_second_for_gate_type(gate_type), scorecard.get_maximum_timing_penalty_for_gate_type(gate_type))} and missed-gate "
                f"penalty {_format_float(scorecard.get_missed_penalty_for_gate_type(gate_type))}."
            )
        except Exception:
            pass
    overrides.extend(_takeoff_landing_gate_overrides(navigation_task))
    overrides.extend(_backtracking_override(navigation_task))
    return _clean_lines(overrides)


def build_navigation_task_information(navigation_task, contestant=None) -> dict[str, Any]:
    """The task's rules in words; given a contestant, the parts that differ per contestant follow that contestant's
    compiled configuration (the 2.A8 route to SP / from FP)."""
    definition = navigation_task.subtype_definition
    subtype = navigation_task.effective_task_subtype
    scorecard = navigation_task.scorecard
    task_config = navigation_task.task_config or {}
    family_display_name = FAMILY_DISPLAY_NAMES.get(navigation_task.coarse_task_family, navigation_task.coarse_task_family)
    subtype_display_name = definition.display_name if definition else family_display_name

    info = {
        "family_display_name": family_display_name,
        "subtype_key": subtype,
        "subtype_display_name": subtype_display_name,
        "objective": "",
        "summary": [],
        "scoring": [],
        "penalties": [],
        "overrides": [],
    }

    if subtype == CURVE_NAVIGATION_TIME_ESTIMATION:
        info["objective"] = "Precisely fly the drawn course, cross known time gates at declared times, and validate the flown path through hidden gates."
        info["summary"] = _clean_lines([
            "Pilots receive a line drawn on the map plus known time gates where crossing times are declared before take-off.",
            "Navigation starts at SP and ends at FP; hidden gates validate that the route is flown correctly and in order.",
            "If a time gate is crossed more than once, timing is taken from the first crossing.",
        ])
        info["scoring"] = _clean_lines([
            "Spatial precision scores hidden gates correctly crossed in order and direction.",
            "Time precision scores the sum of absolute errors at the known time gates.",
            "Total score is the combined hidden-gate and time-precision result, normalized to the task maximum.",
        ])
        info["penalties"] = [_backtracking_line(navigation_task)]
        if task_config.get("curve_navigation_tmax_seconds"):
            info["overrides"].append(
                f"Configured Tmax is {int(task_config['curve_navigation_tmax_seconds'])} seconds from SP to FP."
            )
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == PRECISION_NAVIGATION:
        info["objective"] = "Fly the published circuit at constant speed on each leg and hit the declared timing points as accurately as possible."
        info["summary"] = _clean_lines([
            "Competitors declare estimated arrival times at each turn point including finish before take-off.",
            "Each leg must be flown at constant speed, although different legs may use different speeds.",
            "Hidden timing gates may be placed along the course corridors.",
        ])
        info["scoring"] = _clean_lines([
            "Each correctly crossed hidden gate contributes route score.",
            "Each second of timing error reduces the timing component, up to the configured maximum per gate.",
            "Total score combines route precision and timing precision and is normalized to the task maximum.",
        ])
        info["penalties"] = [_backtracking_line(navigation_task)]
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == CONTRACT_NAVIGATION_TIME_CONTROLS:
        info["objective"] = "Fly a declared ordered sequence of turn points, hit MP at T seconds after SP and FP at 2T seconds after SP, and keep the declared order valid."
        info["summary"] = _clean_lines([
            "SP, MP, and FP are mandatory; pilots declare the rest of the turnpoint order before take-off.",
            "Declared points after MP may not be flown before MP time without becoming invalid.",
            "Turnpoints may only be visited once.",
        ])
        info["scoring"] = _clean_lines([
            "Turnpoint score counts declared points flown in order and deducts points for declared points not validated.",
            "Time score uses the absolute timing error at SP, MP, and FP, each capped by the configured maximum error.",
            "Total score combines ordered-point validity and mandatory time-point precision.",
        ])
        info["penalties"] = [_backtracking_line(navigation_task)]
        if task_config.get("contract_time_seconds"):
            info["overrides"].append(f"Configured contract time T is {int(task_config['contract_time_seconds'])} seconds.")
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == KNOWN_CIRCUIT:
        info["objective"] = "Follow the known circuit, identify evidence targets correctly, and validate the route with hidden gates and any configured timing or speed elements."
        info["summary"] = _clean_lines([
            "Competitors receive the known route, start/finish definition, and any marker or photo-identification material before flight.",
            "The task may include hidden gates, map placement, optional timing gates, and optional speed elements.",
            "The task may finish with an outlanding and uses quarantine after landing for scoring.",
        ])
        info["scoring"] = _clean_lines([
            "Spatial precision scores hidden gates and correctly placed/identified evidence targets.",
            "If timing is included, each crossed timing gate contributes value minus timing error.",
            "If a speed element is included, the speed component is normalized against the task maximum.",
        ])
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Crossing a hidden gate twice invalidates that gate.",
            _backtracking_line(navigation_task),
        ])
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == UNKNOWN_LEGS:
        info["objective"] = "Follow the published initial guidance, identify the unknown-leg transitions correctly, and validate the route and evidence just as flown."
        info["summary"] = _clean_lines([
            "Certain markers or ground features define where a new heading or leg starts.",
            "The task may include hidden gates, optional timing or speed sections, and optional sealed instructions.",
            "The task may finish with an outlanding and uses quarantine after landing for scoring.",
        ])
        info["scoring"] = _clean_lines([
            "Spatial precision scores hidden gates and correctly placed/identified evidence targets.",
            "Optional timing and speed components are added exactly as briefed for the task.",
            "Total score is the sum of the active spatial, timing, and speed components, normalized to the task maximum.",
        ])
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Crossing a hidden gate twice invalidates that gate.",
            "A broken envelope seal penalty may apply when that task option is used.",
            _backtracking_line(navigation_task),
        ])
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == TURNPOINT_HUNT:
        info["objective"] = "Visit as many scored targets as possible within the task time, while keeping the declared sequence valid and hitting the three compulsory timing gates accurately."
        info["summary"] = _clean_lines([
            "All target locations and scores are published before take-off.",
            "Pilots declare both the predicted target sequence and the predicted gate times before take-off.",
            "Three compulsory timing gates must be crossed within the configured tolerance; one may require a precision touchdown depending on the briefing.",
        ])
        info["scoring"] = _clean_lines([
            "Turnpoint and gate values are accumulated according to the declared sequence and successfully collected targets.",
            _hunt_timing_line(navigation_task),
            "Sequence correctness and collected target values both contribute to the task result.",
        ])
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Wrongly identified photo/map evidence is a 50% penalty of that target score.",
            "Time over the maximum task duration is penalized per second, according to the scorecard, when a maximum is set.",
        ])
        info["overrides"].extend(_maximum_duration_override(navigation_task))
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == CIRCLE:
        circle = CimaScoringConfig.from_scorecard(scorecard)
        min_radius = task_config.get("circle_radius_min_m", circle.circle_radius_min_m)
        max_radius = task_config.get("circle_radius_max_m", circle.circle_radius_max_m)
        info["objective"] = "Fly a precise left-hand circle around the center marker, within the allowed radius band, after entering straight over SP and CM."
        info["summary"] = _clean_lines([
            "The pilot must overfly SP and CM in a straight initial line before banking left into the circle.",
            "The first 180° are for orientation only and are not scored.",
            "Scoring starts after the entry line and covers the next 360°, ending when the entry line is crossed again before leaving toward the next waypoint.",
        ])
        info["scoring"] = _clean_lines([
            "Circle score is based on P = (Rmin / Rmax - 0.5) * 500, capped at 250 points.",
            "The maximum score is achieved by flying a truly circular path within the allowed radius band.",
            f"A {_number(circle.circle_altitude_penalty_percent)}% penalty applies if altitude spread exceeds "
            f"{_number(circle.circle_altitude_band_ft)} ft / {round(circle.circle_altitude_band_ft * 0.3048)} m between lowest and highest height during the scored circle.",
        ])
        info["penalties"] = _clean_lines([
            "A 100% penalty applies if the circle is flown clockwise.",
            f"A {_number(circle.circle_centre_outside_penalty_percent)}% penalty applies if CM is outside the flown circle.",
            "A 100% penalty applies if entry is not flown over the briefed SP/CM line limits.",
            "A 100% penalty applies if the aircraft leaves the permitted radius band.",
            "A 100% penalty applies if Rmin / Rmax is 0.5 or smaller.",
        ])
        info["overrides"].append(
            f"Configured radius band is {_format_float(min_radius)} m to {_format_float(max_radius)} m."
        )
    elif subtype == ANR_CATALOGUE:
        auxiliary_routes = {
            (True, True): ("the route to SP and the route from FP", "the route to SP and from FP back to the airfield"),
            (True, False): ("the route to SP", "the route to SP"),
            (False, True): ("the route from FP", "the route from FP back to the airfield"),
            (False, False): None,
        }[_auxiliary_route_paths(navigation_task, contestant)]
        if auxiliary_routes:
            info["objective"] = f"Fly the published ANR corridor at the briefed speed and timing, including {auxiliary_routes[0]}, while avoiding backtracking and route deviations."
            preparation = f"Pilots prepare in quarantine and receive the route corridor, SP/FP timings, and {auxiliary_routes[1]}."
        else:
            info["objective"] = "Fly the published ANR corridor at the briefed speed and timing, while avoiding backtracking and route deviations."
            preparation = "Pilots prepare in quarantine and receive the route corridor and SP/FP timings."
        info["summary"] = _clean_lines([
            preparation,
            "SP and FP each use a 0.6 NM gate unless specifically briefed otherwise.",
            "Real-time scoring may be used when the approved live-tracking system is active.",
        ])
        info["scoring"] = _clean_lines(_catalogue_anr_scoring_lines(navigation_task, contestant))
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Intentional failure to follow task instructions is a 100% penalty.",
            f"Backtracking or circling more than {_number(scorecard.backtracking_bearing_difference)}° while leaving or re-entering the corridor gives {_number(scorecard.backtracking_penalty)} points each.",
        ])
        info["overrides"].extend(_anr_family_overrides(navigation_task))
    elif subtype == LIMITED_FUEL_TURNPOINT_HUNT:
        info["objective"] = "Visit as many scored targets as possible within the task time on limited fuel, while meeting the compulsory timing gates and any configured fuel-compliance conditions."
        info["summary"] = _clean_lines([
            "All target locations and scores are published before take-off together with the specified fuel quantity.",
            "Pilots declare the gate times and predicted target sequence before take-off.",
            "Three compulsory timing gates must be crossed within the configured tolerance; one may require a precision touchdown depending on the briefing.",
        ])
        info["scoring"] = _clean_lines([
            "Every target collected scores its value and every compulsory timing gate crossed scores 200 less its timing error, in whatever order the targets are flown.",
            _hunt_timing_line(navigation_task),
            "Fuel-compliance effects are applied in addition to the normal turnpoint-hunt sequence and timing scoring.",
        ])
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Wrongly identified photo/map evidence is a 50% penalty of that target score.",
            "Time over the maximum task duration is penalized per second, according to the scorecard, when a maximum is set.",
        ])
        info["overrides"].extend(_maximum_duration_override(navigation_task))
        info["overrides"].append(
            f"Configured fuel deadline penalty is {_number(scorecard.fuel_deadline_penalty)} points."
        )
        info["overrides"].extend(_precision_family_overrides(navigation_task))
    elif subtype == DURATION:
        info["objective"] = "Fly for as long as possible on the specified fuel, land in the permitted area, and satisfy any residual-fuel requirement if one is configured."
        info["summary"] = _clean_lines([
            "The task is fuel-limited and normally ends with landing in a designated landing area briefed by the organizer.",
            "If a residual-fuel requirement is configured, quarantine fuel checking applies after landing.",
            "The longest flight scores the task value and every other flight in proportion to its time airborne.",
        ])
        info["scoring"] = _clean_lines([
            "The duration result is the airborne duration measured from take-off to landing.",
            "The task score is the task value times the flight's duration divided by the longest duration of the task, so it can change until every flight is finished.",
            "Landing-area and residual-fuel requirements are enforced through the configured task rules.",
        ])
        info["penalties"] = _clean_lines([
            "Breach of quarantine is a 100% penalty.",
            "Flight in a prohibited area is a 100% penalty.",
            "Landing outside the specified area but inside the airfield boundary is scored as briefed.",
        ])
        landing_penalty = getattr(navigation_task.scorecard, "duration_landing_area_penalty_percent", None)
        if landing_penalty is not None:
            info["overrides"].append(
                f"Landing outside the specified area costs {_format_float(landing_penalty)}% of the task score."
            )
        if task_config.get("duration_residual_fuel_required"):
            info["overrides"].append("Residual fuel is required at landing for this task.")
        if task_config.get("duration_landing_area_polygon"):
            # This task_config value is display-only: it is not read by
            # DurationCalculator or ContestantTaskCompiler, which both derive
            # the actual scored landing area from the EditableRoute's
            # authored duration_landing_area zone. Say so explicitly so this
            # sentence cannot be mistaken for confirmation that setting the
            # task_config value affects scoring.
            info["overrides"].append(
                "A landing area polygon is noted in the task configuration for reference; scoring uses the "
                "landing area zone drawn in the route editor, not this configuration value."
            )
    elif subtype == LEGACY_PRECISION:
        info["objective"] = (
            "Cross each timing gate as close as possible to the declared time while recognising the "
            "provided ground-feature pictures along the route."
        )
        info["summary"] = _clean_lines(
            [
                "The only navigation tools available to the pilot are a paper map annotated with the "
                "prescribed route and the expected passing times for the gates.",
            ]
        )
        info["overrides"].extend(_legacy_precision_overrides(navigation_task))
    elif subtype == LEGACY_ANR_CORRIDOR:
        info["objective"] = (
            "Keep the aircraft inside the predefined corridor and cross the start and finish lines at "
            "the predefined times."
        )
        info["overrides"].extend(_legacy_anr_corridor_overrides(navigation_task))
    elif subtype in (LEGACY_AIRSPORTS, LEGACY_AIRSPORT_CHALLENGE):
        info["objective"] = (
            "Cross the known and secret gates at the declared times while remaining inside the corridor "
            "and avoiding any prohibited or penalty zones."
        )
        info["summary"] = _clean_lines(
            [
                "The only navigation tools available to the pilot are a paper map annotated with the "
                "prescribed route and the expected passing times for the scorecard.",
            ]
        )
        info["overrides"].extend(_legacy_airsports_family_overrides(navigation_task))
    elif subtype == LEGACY_POKER:
        info["objective"] = "Fly the published track and collect a playing card at each waypoint to form the best poker hand."
        info["summary"] = _clean_lines(
            [
                "Each aircraft receives a playing card at each waypoint along a track covering a set of airports or waypoints.",
                "At the end of the run the collected cards are evaluated as a poker hand; the crew with the highest hand wins.",
            ]
        )
    elif subtype == LEGACY_LANDING:
        info["objective"] = "Fly the published landing pattern and cross the landing gate as accurately as possible on each round."
        info["summary"] = _clean_lines(
            [
                "Each successful pass through the landing gate currently scores one point as a completed landing round.",
            ]
        )
    else:
        coarse_family = navigation_task.coarse_task_family or family_display_name
        info["objective"] = f"This task uses the {str(coarse_family).lower()} family."
        info["summary"] = [f"Task subtype: {subtype_display_name}."]
        if navigation_task.coarse_task_family == PRECISION:
            info["overrides"].extend(_precision_family_overrides(navigation_task))
        elif navigation_task.coarse_task_family == ANR_CORRIDOR:
            info["overrides"].extend(_anr_family_overrides(navigation_task))

    info["summary"] = _clean_lines(info["summary"])
    info["scoring"] = _clean_lines(info["scoring"])
    info["penalties"] = _clean_lines(info["penalties"])
    info["overrides"] = _clean_lines(info["overrides"])
    return info


def subtype_repeats_family(info: dict) -> bool:
    """True when the task type's name says the same as its family's, so showing both adds nothing."""
    return (info["family_display_name"] or "").strip().lower() == (info["subtype_display_name"] or "").strip().lower()


def build_navigation_task_rules_text(navigation_task, contestant=None) -> str:
    """Plain text (paragraphs separated by blank lines) for the flight order, which embeds it as a Typst string."""
    info = build_navigation_task_information(navigation_task, contestant)
    paragraphs = [f"Task family: {info['family_display_name']}"]
    if not subtype_repeats_family(info):
        paragraphs.append(f"Task subtype: {info['subtype_display_name']}")
    paragraphs.append(f"Objective: {info['objective']}")
    if info["summary"]:
        paragraphs.append("Summary: " + " ".join(info["summary"]))
    if info["scoring"]:
        paragraphs.append("Scoring: " + " ".join(info["scoring"]))
    if info["penalties"]:
        paragraphs.append("Penalties: " + " ".join(info["penalties"]))
    if info["overrides"]:
        paragraphs.append("Current task-specific values: " + " ".join(info["overrides"]))
    return "\n\n".join(paragraphs)
