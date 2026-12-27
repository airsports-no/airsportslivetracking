"""Test flights: generated flights an organiser makes for a navigation task to see how it is scored.

An organiser asks for one flight that is flown perfectly and/or one that makes chosen errors. Each is a real contestant
of the task, marked `Contestant.is_test_flight`, with a pilot, crew, team and aeroplane of its own that are clearly named
and shared by every task of the contest. The track comes from display.services.synthetic_flight_choices and is scored the
way an uploaded GPX file is (display.tasks.import_gpx_track), so the scores are those of the real calculators.

A test flight takes part in the scoring of the task like any contestant (in a CIMA task it moves Qmax), but it never
counts against the contest's pilot limit and never takes a token (see capacity_enforcement and ContestantTrack).
"""

import datetime
import logging
import random
import zoneinfo
from dataclasses import dataclass, field
from typing import Callable, Optional

from django.core.exceptions import ValidationError
from django.db import transaction

from display.models import (
    Aeroplane,
    Contest,
    ContestSummary,
    ContestTeam,
    Contestant,
    ContestantTrack,
    Crew,
    NavigationTask,
    Person,
    TaskSummary,
    Team,
    TeamTestScore,
)
from display.models.team_structure import TEST_FLIGHT_EMAIL_DOMAIN
from display.services import synthetic_flight_choices as choices_module
from display.services.gpx_import_status import gpx_import_failure, record_gpx_import_failure
from display.services.contestant_persistence import create_contestant_with_related_state
from display.services.synthetic_flight import LateralOffset, MissGate, SkipGate, TimeOffset
from display.services.synthetic_flight_choices import (
    GENERATORS,
    SyntheticFlightError,
    positions_to_gpx,
    synthetic_flight_for,
    task_type_definition,
)
from display.tasks import import_gpx_track
from display.utilities.traccar_factory import get_traccar_instance
from display.utilities.calculator_running_utilities import is_calculator_running
from display.utilities.tracking_definitions import TRACKING_DEVICE, TrackingService

# The module is called test_*: tell pytest it holds no tests (test_flights_status is a function of the application)
__test__ = False

logger = logging.getLogger(__name__)

PERFECT = "perfect"
WITH_ERRORS = "errors"
KINDS = (PERFECT, WITH_ERRORS)

DEFAULT_AIR_SPEED_KT = 70.0
# What a flight is scheduled for in the task's own plan: the tracker is handed out this long before take-off and the
# tracking window is long enough for any task.
TRACKER_START_MINUTES_BEFORE_TAKE_OFF = 10
TRACKING_WINDOW_HOURS = 5

EMAIL_DOMAIN = TEST_FLIGHT_EMAIL_DOMAIN
TRACKER_ID_PREFIX = "test-flight"

_KIND_NAMES = {
    PERFECT: ("Test pilot", "(perfect flight)", "P"),
    WITH_ERRORS: ("Test pilot", "(with errors)", "E"),
}

# The families of errors an organiser can choose from
GATE_TIMED = "gate_timed"
CONTRACT = "contract"
HUNT = "hunt"
CIRCLE_FAMILY = "circle"
DURATION_FAMILY = "duration"
POKER_FAMILY = "poker"
NO_ERRORS = "none"

_FAMILY_OF_GENERATOR: dict[Callable, str] = {
    choices_module._gate_timed: GATE_TIMED,
    choices_module._contract: CONTRACT,
    choices_module._hunt: HUNT,
    choices_module._circle: CIRCLE_FAMILY,
    choices_module._duration: DURATION_FAMILY,
    choices_module._poker: POKER_FAMILY,
    # The landing task counts the crossings of its landing gate, but nothing says how many a crew is expected to make,
    # so "fewer rounds than expected" means nothing: the task has no errors to choose.
    choices_module._landing: NO_ERRORS,
}


def error_family(navigation_task) -> str:
    """The family of errors of the navigation task's type (see available_errors)."""
    definition = task_type_definition(_Dummy(navigation_task))
    return _FAMILY_OF_GENERATOR[GENERATORS[definition.key]]


class TestFlightsUnavailable(Exception):
    """A service the test flights depend on (the job queue) cannot be reached; the message is for the organiser."""

    __test__ = False  # not a test class, whatever its name


@dataclass
class _Dummy:
    """task_type_definition only reads the contestant's task."""

    navigation_task: object


# ---------------------------------------------------------------------------------------------------------------------
# The errors that can be chosen
# ---------------------------------------------------------------------------------------------------------------------


def _parameter(
    name, label, kind, default=None, choices=None, unit=None, help_text=None, minimum=None, maximum=None
) -> dict:
    """A parameter of an error. A number has the `min` and `max` it may have (both included): a request outside them is
    refused before anything is made (the dialog can use them as the limits of its fields)."""
    parameter = {"name": name, "label": label, "type": kind, "default": default}
    if choices is not None:
        parameter["choices"] = list(choices)
    if unit:
        parameter["unit"] = unit
    if help_text:
        parameter["help"] = help_text
    if minimum is not None:
        parameter["min"] = minimum
    if maximum is not None:
        parameter["max"] = maximum
    return parameter


def _error(key, label, description, parameters) -> dict:
    return {"key": key, "label": label, "description": description, "parameters": parameters}


def _route_gate_names(navigation_task) -> tuple[list[str], list[str]]:
    """(the gates with an expected time, every gate) of the route in route order. The route as it is authored: a task
    whose route depends on the declaration may fly other gates, which is checked when the flight is made."""
    timed, every = [], []
    for waypoint in navigation_task.route.waypoints:
        if waypoint.type == "dummy" or getattr(waypoint, "on_curved_segment", False):
            continue
        every.append(waypoint.name)
        if waypoint.time_check:
            timed.append(waypoint.name)
    return timed, every


DEFAULT_SECONDS_LATE = 30
KNOT_IN_M_PER_S = 1852.0 / 3600.0

# The limits of the numbers an error takes (see _parameter). A flight is made at one position a second, in the request.
MAXIMUM_METRES_WIDE = 20000.0  # flown to the side of a gate
MINIMUM_CIRCLE_RADIUS_M = 1.0
MAXIMUM_CIRCLE_RADIUS_M = 5000.0  # CIMA's limits are 200 to 750 m
MAXIMUM_CIRCLE_SHIFT_M = 10000.0
MINIMUM_AIRBORNE_MINUTES = 1.0
# What follows the take-off of the tracking window of a flight (_create_contestant), which no flight may outlast, less
# a margin for the take-off, the standstill after the landing and the scoring
_WINDOW_AFTER_TAKE_OFF_MINUTES = TRACKING_WINDOW_HOURS * 60 - TRACKER_START_MINUTES_BEFORE_TAKE_OFF - 5
MAXIMUM_ERRORS = 20


def maximum_airborne_minutes(navigation_task) -> float:
    """The longest airborne time a flight can be asked for: the task's maximum duration when it has one, and in any case
    what fits the contestant's tracking window."""
    maximum = navigation_task.scorecard.maximum_task_duration_minutes
    return float(min(_WINDOW_AFTER_TAKE_OFF_MINUTES, maximum) if maximum else _WINDOW_AFTER_TAKE_OFF_MINUTES)


def maximum_seconds_off(navigation_task) -> float:
    """The most seconds a gate can be asked to be late or early: as long as a flight can last (what the legs of the
    route allow is checked when the flight is made, and said in words)."""
    return 60.0 * maximum_airborne_minutes(navigation_task)


def default_seconds_late(navigation_task, gate: Optional[str]) -> int:
    """30 seconds, or less where the gate is so close to the next gate with a time that 30 seconds would not fit
    (the route's own distance at the default air speed; half the time to the next gate, at least one second). The
    last gate has only the lead-out after it, which is longer than that."""
    if gate is None:
        return DEFAULT_SECONDS_LATE
    waypoints = list(navigation_task.route.waypoints)
    start = next((i for i, waypoint in enumerate(waypoints) if waypoint.name == gate), None)
    if start is None:
        return DEFAULT_SECONDS_LATE
    metres = 0.0
    for index in range(start, len(waypoints) - 1):
        distance = getattr(waypoints[index], "distance_next", -1)
        if distance is None or distance < 0:
            return DEFAULT_SECONDS_LATE
        metres += distance
        following = waypoints[index + 1]
        if following.time_check and not getattr(following, "on_curved_segment", False):
            room = metres / (DEFAULT_AIR_SPEED_KT * KNOT_IN_M_PER_S)
            return DEFAULT_SECONDS_LATE if room > 2 * DEFAULT_SECONDS_LATE else max(1, int(room // 2))
    return DEFAULT_SECONDS_LATE


def _catalogue_names(navigation_task) -> list[str]:
    editable_route = navigation_task.editable_route
    if editable_route is None:
        return []
    return [
        feature["properties"]["name"]
        for feature in editable_route.get_catalogue_turnpoints()
        if feature["properties"].get("name")
    ]


def _known_time_gate_names(navigation_task) -> list[str]:
    editable_route = navigation_task.editable_route
    if editable_route is None:
        return []
    return [feature["properties"]["name"] for feature in editable_route.get_known_time_gates()]


def gate_names(navigation_task, family: str) -> dict:
    """The gate names the parameters of the errors choose from: `timed`, `gates` (what can be missed or flown wide of)
    and `points` (the free catalogue points a declaration may contain)."""
    if family == GATE_TIMED or family == POKER_FAMILY:
        timed, every = _route_gate_names(navigation_task)
        return {"timed": timed, "gates": every, "points": []}
    if family == CONTRACT:
        waypoints = [name for name in _route_gate_names(navigation_task)[1]]
        timed = [waypoints[0], waypoints[1], waypoints[-1]] if len(waypoints) >= 3 else waypoints
        points = _catalogue_names(navigation_task)
        return {"timed": timed, "gates": timed + points, "points": points}
    if family == HUNT:
        timed = _known_time_gate_names(navigation_task)
        points = _catalogue_names(navigation_task)
        return {"timed": timed, "gates": timed + points, "points": points}
    return {"timed": [], "gates": [], "points": []}


def available_errors(navigation_task) -> list[dict]:
    """The errors the organiser can choose for a flight of this task, as plain data: a `key`, a `label`, a one-line
    `description` and the `parameters` (each with a `name`, `label`, `type` of `gate`, `seconds`, `metres`, `minutes`,
    `flag`, a `default` and, for a gate, the `choices` of valid gate names). Empty for a task type that has none."""
    family = error_family(navigation_task)
    names = gate_names(navigation_task, family)
    if family in (GATE_TIMED, CONTRACT, HUNT):
        errors = [
            _error(
                "time_offset",
                "Late or early at a gate",
                "Crosses the gate this many seconds after its time (a negative number: before it).",
                [
                    _parameter("gate", "Gate", "gate", names["timed"][0] if names["timed"] else None, names["timed"]),
                    _parameter(
                        "seconds",
                        "Seconds late (negative: early)",
                        "seconds",
                        default_seconds_late(navigation_task, names["timed"][0] if names["timed"] else None)
                        if family == GATE_TIMED
                        else DEFAULT_SECONDS_LATE,
                        unit="s",
                        minimum=-maximum_seconds_off(navigation_task),
                        maximum=maximum_seconds_off(navigation_task),
                    ),
                ],
            ),
            _error(
                "missed_gate",
                "Missed gate",
                "Passes the gate just outside the end of its gate line, so the gate is not crossed.",
                [_parameter("gate", "Gate", "gate", names["gates"][0] if names["gates"] else None, names["gates"])],
            ),
            _error(
                "wide_of_gate",
                "Flying wide of a gate",
                "Passes the gate this many metres to the right of its middle (a negative number: to the left); beyond "
                "half its width the gate is missed, and in a corridor task the corridor is left.",
                [
                    _parameter("gate", "Gate", "gate", names["gates"][0] if names["gates"] else None, names["gates"]),
                    _parameter(
                        "metres",
                        "Metres to the right (negative: to the left)",
                        "metres",
                        500,
                        unit="m",
                        minimum=-MAXIMUM_METRES_WIDE,
                        maximum=MAXIMUM_METRES_WIDE,
                    ),
                ],
            ),
        ]
        if family in (CONTRACT, HUNT):
            errors.append(
                _error(
                    "skipped_point",
                    "Skipping a declared point",
                    "The point is part of the declaration but the flight goes past it without visiting it.",
                    [
                        _parameter(
                            "point", "Point", "gate", names["points"][0] if names["points"] else None, names["points"]
                        )
                    ],
                )
            )
        return errors
    if family == CIRCLE_FAMILY:
        return [
            _error(
                "radius_varies",
                "A radius that varies",
                "The radius of the circle varies between Rmin and Rmax; the score follows Rmin / Rmax.",
                [
                    _parameter(
                        "rmin_m",
                        "Rmin",
                        "metres",
                        400,
                        unit="m",
                        minimum=MINIMUM_CIRCLE_RADIUS_M,
                        maximum=MAXIMUM_CIRCLE_RADIUS_M,
                    ),
                    _parameter(
                        "rmax_m",
                        "Rmax",
                        "metres",
                        600,
                        unit="m",
                        minimum=MINIMUM_CIRCLE_RADIUS_M,
                        maximum=MAXIMUM_CIRCLE_RADIUS_M,
                    ),
                ],
            ),
            _error(
                "circle_beside_centre",
                "A circle flown beside the centre",
                "The circle is flown around a point this far beyond the centre, which is outside it when the distance "
                "is more than the radius.",
                [
                    _parameter(
                        "metres",
                        "Distance from the centre",
                        "metres",
                        1200,
                        unit="m",
                        minimum=1.0,
                        maximum=MAXIMUM_CIRCLE_SHIFT_M,
                    )
                ],
            ),
        ]
    if family == DURATION_FAMILY:
        return [
            _error(
                "short_flight",
                "A short airborne time",
                "Stays in the air for this many minutes, less than the flight that scores the most.",
                [
                    _parameter(
                        "minutes",
                        "Minutes airborne",
                        "minutes",
                        min(5, maximum_airborne_minutes(navigation_task)),
                        unit="min",
                        minimum=MINIMUM_AIRBORNE_MINUTES,
                        maximum=maximum_airborne_minutes(navigation_task),
                    )
                ],
            ),
            _error(
                "landing_outside_area",
                "Landing outside the landing area",
                "Comes to rest beyond the landing area.",
                [],
            ),
        ]
    if family == POKER_FAMILY:
        return [
            _error(
                "skipped_gate",
                "Skipping a gate",
                "Does not fly through the gate, so its card is not collected.",
                [_parameter("gate", "Gate", "gate", names["gates"][0] if names["gates"] else None, names["gates"])],
            )
        ]
    return []


# ---------------------------------------------------------------------------------------------------------------------
# Validating a request
# ---------------------------------------------------------------------------------------------------------------------


def _number(
    error: dict,
    name: str,
    label: str,
    *,
    positive: bool = False,
    nonzero: bool = False,
    limits: Optional[dict] = None,
) -> float:
    """The number the request gives for `name`: finite, and within the `min` and `max` of the parameter (`limits`, the
    definition from available_errors)."""
    value = error.get(name)
    if isinstance(value, bool):
        raise ValidationError(f"{label} must be a number (it is {value!r}).")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} must be a number (it is {value!r}).") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise ValidationError(f"{label} must be a number (it is {value!r}).")
    if positive and number <= 0:
        raise ValidationError(f"{label} must be more than zero.")
    if nonzero and number == 0:
        raise ValidationError(f"{label} must not be zero.")
    minimum, maximum = (limits or {}).get("min"), (limits or {}).get("max")
    unit = f" {limits['unit']}" if limits and limits.get("unit") else ""
    if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        if minimum is not None and maximum is not None:
            range_text = f"between {minimum:.10g} and {maximum:.10g}{unit}"
        elif maximum is not None:
            range_text = f"at most {maximum:.10g}{unit}"
        else:
            range_text = f"at least {minimum:.10g}{unit}"
        raise ValidationError(f"{label} must be {range_text} for this task (it is {number:.10g}{unit}).")
    return number


def _limits(definition: dict, name: str) -> dict:
    """The parameter `name` of an error definition of available_errors."""
    return next(parameter for parameter in definition["parameters"] if parameter["name"] == name)


def _gate(error: dict, name: str, valid: list[str], what: str) -> str:
    value = error.get(name)
    if value not in valid:
        listed = ", ".join(valid) if valid else "none"
        raise ValidationError(
            f"{value!r} is not a valid {what} for this task. The ones that can be used are: {listed}."
        )
    return value


@dataclass
class _Chosen:
    """The errors of a request, translated for synthetic_flight_for."""

    deviations: list
    options: dict
    include_points: list
    # Each error in words for the organiser, in the order of the request. The offsets of the same gate add up in the
    # flight (synthetic_flight.TimeOffset and LateralOffset), so they are described once per gate, by their sum: the
    # list holds ("time", gate) or ("wide", gate) at the place of the first one, and the sums are below.
    descriptions: list = field(default_factory=list)
    seconds_late: dict = field(default_factory=dict)
    metres_right: dict = field(default_factory=dict)

    def add_time_offset(self, gate: str, seconds: float):
        if gate not in self.seconds_late:
            self.descriptions.append(("time", gate))
        self.seconds_late[gate] = self.seconds_late.get(gate, 0.0) + seconds

    def add_lateral_offset(self, gate: str, metres: float):
        if gate not in self.metres_right:
            self.descriptions.append(("wide", gate))
        self.metres_right[gate] = self.metres_right.get(gate, 0.0) + metres

    def summary_lines(self) -> list[str]:
        lines = []
        for item in self.descriptions:
            if isinstance(item, str):
                lines.append(item)
            elif item[0] == "time":
                seconds = self.seconds_late[item[1]]
                if seconds == 0:
                    lines.append(f"Crosses {item[1]} on time (the offsets chosen for it cancel out).")
                else:
                    lines.append(f"Crosses {item[1]} {_seconds_words(seconds)} {'late' if seconds > 0 else 'early'}.")
            else:
                metres = self.metres_right[item[1]]
                if metres == 0:
                    lines.append(f"Passes {item[1]} through its middle (the offsets chosen for it cancel out).")
                else:
                    lines.append(
                        f"Passes {item[1]} {_amount(metres)} m to the {'right' if metres > 0 else 'left'} of its middle."
                    )
        return lines


def _amount(value) -> str:
    """A number as a person writes it: 26, not 26.0."""
    return f"{abs(float(value)):g}"


def _seconds_words(seconds) -> str:
    return f"{_amount(seconds)} second{'' if abs(float(seconds)) == 1 else 's'}"


def _translate_errors(navigation_task, errors: list[dict]) -> _Chosen:
    family = error_family(navigation_task)
    available = {error["key"]: error for error in available_errors(navigation_task)}
    if not available:
        raise ValidationError(
            "This type of task has no errors to choose from, so a flight with errors cannot be made. "
            "Make the perfect flight instead."
        )
    if len(errors) > MAXIMUM_ERRORS:
        raise ValidationError(f"Choose at most {MAXIMUM_ERRORS} errors for a flight (there are {len(errors)}).")
    names = gate_names(navigation_task, family)
    chosen = _Chosen([], {}, [])
    seen_single = set()
    for error in errors:
        if not isinstance(error, dict) or "key" not in error:
            raise ValidationError("Every error needs a key.")
        key = error["key"]
        if key not in available:
            raise ValidationError(
                f"{key!r} is not an error of this type of task. The errors that can be chosen are: "
                f"{', '.join(available)}."
            )
        label = available[key]["label"]
        definition = available[key]
        if key == "time_offset":
            gate = _gate(error, "gate", names["timed"], "gate with a time")
            seconds = _number(error, "seconds", "Seconds", nonzero=True, limits=_limits(definition, "seconds"))
            chosen.deviations.append(TimeOffset(gate, seconds))
            chosen.add_time_offset(gate, seconds)
        elif key == "missed_gate":
            gate = _gate(error, "gate", names["gates"], "gate")
            chosen.deviations.append(MissGate(gate))
            chosen.descriptions.append(f"Misses {gate}.")
            if gate in names["points"]:
                chosen.include_points.append(gate)
        elif key == "wide_of_gate":
            gate = _gate(error, "gate", names["gates"], "gate")
            metres = _number(error, "metres", "Metres", nonzero=True, limits=_limits(definition, "metres"))
            chosen.deviations.append(LateralOffset(gate, metres))
            chosen.add_lateral_offset(gate, metres)
            if gate in names["points"]:
                chosen.include_points.append(gate)
        elif key == "skipped_point":
            point = _gate(error, "point", names["points"], "point")
            chosen.deviations.append(SkipGate(point))
            chosen.descriptions.append(f"Goes past the declared point {point} without visiting it.")
            chosen.include_points.append(point)
        elif key == "skipped_gate":
            gate = _gate(error, "gate", names["gates"], "gate")
            chosen.options.setdefault("skip_gates", []).append(gate)
            chosen.descriptions.append(f"Does not fly through {gate}, so its card is not collected.")
        else:
            if key in seen_single:
                raise ValidationError(f"{label} can only be chosen once.")
            seen_single.add(key)
            if key == "radius_varies":
                rmin = _number(error, "rmin_m", "Rmin", positive=True, limits=_limits(definition, "rmin_m"))
                rmax = _number(error, "rmax_m", "Rmax", positive=True, limits=_limits(definition, "rmax_m"))
                if rmin >= rmax:
                    raise ValidationError("Rmin must be less than Rmax for the radius to vary.")
                chosen.options["radius_range_m"] = (rmin, rmax)
                chosen.descriptions.append(
                    f"Flies a circle whose radius varies between {_amount(rmin)} and {_amount(rmax)} m."
                )
            elif key == "circle_beside_centre":
                chosen.options["centre_shift_m"] = _number(
                    error, "metres", "The distance", positive=True, limits=_limits(definition, "metres")
                )
                chosen.descriptions.append(
                    f"Flies the circle around a point {_amount(chosen.options['centre_shift_m'])} m beyond the centre."
                )
            elif key == "short_flight":
                chosen.options["airborne_minutes"] = _number(
                    error, "minutes", "The minutes", positive=True, limits=_limits(definition, "minutes")
                )
                minutes = chosen.options["airborne_minutes"]
                chosen.descriptions.append(
                    f"Stays in the air for only {_amount(minutes)} minute{'' if minutes == 1 else 's'}."
                )
            elif key == "landing_outside_area":
                chosen.options["landing_outside_area"] = True
                chosen.descriptions.append("Lands outside the landing area.")
    if not chosen.deviations and not chosen.options:
        raise ValidationError("Choose at least one error for the flight with errors.")
    return chosen


def _flight_summary(kind: str, chosen: Optional[_Chosen], flight) -> list[str]:
    """What the flight does, in plain lines for the organiser (`choices` holds the technical details)."""
    if kind == PERFECT:
        lines = ["Flies the task without errors."]
    else:
        lines = chosen.summary_lines() if chosen else []
    if flight.declaration_created is not None:
        lines.append("A declaration was made for the flight.")
    return lines


def _check_request(navigation_task, perfect, with_errors, errors) -> Optional[_Chosen]:
    if not perfect and not with_errors:
        raise ValidationError("Choose at least one flight: the perfect one, the one with errors, or both.")
    if with_errors:
        if not errors:
            raise ValidationError("Choose at least one error for the flight with errors.")
        return _translate_errors(navigation_task, list(errors))
    return None


# ---------------------------------------------------------------------------------------------------------------------
# The test persons, teams and contestants
# ---------------------------------------------------------------------------------------------------------------------


def _team_identity(contest, kind: str):
    first_name, last_name, letter = _KIND_NAMES[kind]
    return {
        "email": f"{TRACKER_ID_PREFIX}-{letter.lower()}-{contest.pk}@{EMAIL_DOMAIN}",
        "first_name": first_name,
        "last_name": last_name,
        "registration": f"TEST-{contest.pk}-{letter}",
    }


def _test_team(contest, kind: str) -> Team:
    """The team of the test pilot of this kind in the contest, made the first time and used by every task of it."""
    data = _team_identity(contest, kind)
    person = Person.objects.filter(email=data["email"]).first()
    if person is None:
        person = Person.objects.create(first_name=data["first_name"], last_name=data["last_name"], email=data["email"])
    crew, _ = Crew.objects.get_or_create(member1=person, member2=None)
    aeroplane, _ = Aeroplane.objects.get_or_create(registration=data["registration"])
    team, _ = Team.objects.get_or_create(crew=crew, aeroplane=aeroplane, club=None)
    return team


def tracker_id(navigation_task, kind: str) -> str:
    """A device id that no real tracker or phone has: it names the task and the kind of flight."""
    return f"{TRACKER_ID_PREFIX}-{navigation_task.pk}-{kind}"


def _kind_of(contestant) -> str:
    return WITH_ERRORS if (contestant.tracker_device_id or "").endswith(f"-{WITH_ERRORS}") else PERFECT


def _next_contestant_number(navigation_task) -> int:
    numbers = list(navigation_task.contestant_set.values_list("contestant_number", flat=True))
    return max(numbers) + 1 if numbers else 1


def _create_contestant(navigation_task, kind: str, starting_point_time, air_speed) -> Contestant:
    """A contestant scheduled like one added by an organiser (a starting point time, then take-off and tracker start
    from it), through the path the contestant form uses so the contest team, the compiled task and the gate times are
    right. Wind is zero and the schedule is locked so that the scheduler leaves it alone."""
    from display.utilities.simulator_policy import FLIGHT_MODE_REAL, SIMULATOR_ALLOWED

    takeoff_time = starting_point_time - datetime.timedelta(minutes=navigation_task.minutes_to_starting_point)
    tracker_start_time = takeoff_time - datetime.timedelta(minutes=TRACKER_START_MINUTES_BEFORE_TAKE_OFF)
    data = {
        "team": _test_team(navigation_task.contest, kind),
        "contestant_number": _next_contestant_number(navigation_task),
        "takeoff_time": takeoff_time,
        "tracker_start_time": tracker_start_time,
        "finished_by_time": tracker_start_time + datetime.timedelta(hours=TRACKING_WINDOW_HOURS),
        "minutes_to_starting_point": navigation_task.minutes_to_starting_point,
        "air_speed": air_speed,
        "wind_speed": 0,
        "wind_direction": 0,
        "tracking_service": TrackingService.TRACCAR,
        "tracking_device": TRACKING_DEVICE,
        "tracker_device_id": tracker_id(navigation_task, kind),
        "is_test_flight": True,
        "schedule_locked": True,
    }
    if navigation_task.simulator_policy == SIMULATOR_ALLOWED:
        # Contestant.save decides the flight mode of the other policies. The uploaded track is accepted whatever the
        # policy (it does not come through the position processor), so a real flight is as good a label as any.
        data["flight_mode"] = FLIGHT_MODE_REAL
    return create_contestant_with_related_state(navigation_task, data)


def _test_contestants(navigation_task):
    return navigation_task.contestant_set.filter(is_test_flight=True).order_by("contestant_number")


# ---------------------------------------------------------------------------------------------------------------------
# Removing
# ---------------------------------------------------------------------------------------------------------------------


def _remove_contestants(contestants) -> int:
    from display.utilities.calculator_termination_utilities import CalculatorsStillRunning

    removed = 0
    for contestant in list(contestants):
        try:
            contestant.delete()
        except CalculatorsStillRunning as error:
            raise ValidationError(str(error)) from error
        removed += 1
    return removed


def _remove_results_of_team(contest: Contest, team: Team):
    """The team's place in the contest and everything it was scored in, as the organiser's "delete team results" does
    (ContestViewSet.team_results_delete). The results are keyed on the team and protect it, so none may be left. Deleting a
    score recalculates the summaries, which may write a row again: the order is test scores, task summaries, contest
    summaries, and it is repeated until nothing is left."""
    for _ in range(4):
        TeamTestScore.objects.filter(task_test__task__contest=contest, team=team).delete()
        TaskSummary.objects.filter(task__contest=contest, team=team).delete()
        ContestSummary.objects.filter(contest=contest, team=team).delete()
        ContestTeam.objects.filter(contest=contest, team=team).delete()
        if not (
            TeamTestScore.objects.filter(task_test__task__contest=contest, team=team).exists()
            or TaskSummary.objects.filter(task__contest=contest, team=team).exists()
            or ContestSummary.objects.filter(contest=contest, team=team).exists()
        ):
            break


def _delete_traccar_devices(identifiers):
    """Best effort: the devices that were made in Traccar for the test flights (the tracker of the contestant, the app
    and simulator ids of the person). A failure is logged and never stops the removal."""
    try:
        traccar = get_traccar_instance()
        for identifier in identifiers:
            if not identifier:
                continue
            device = traccar.get_device(identifier)
            if device is not None:
                traccar.delete_device(device["id"])
    except Exception:
        logger.exception("Could not delete the Traccar devices %s of removed test flights", list(identifiers))


def _remove_unused_teams(contest: Contest):
    """The test persons, crews, teams and aeroplanes of the contest that no contestant uses any more."""
    for kind in KINDS:
        data = _team_identity(contest, kind)
        person = Person.objects.filter(email=data["email"]).first()
        if person is None:
            continue
        teams = Team.objects.filter(crew__member1=person)
        for team in teams:
            if Contestant.objects.filter(team=team).exists():
                continue
            _remove_results_of_team(contest, team)
            crew, aeroplane = team.crew, team.aeroplane
            team.delete()
            crew.delete()
            if not Team.objects.filter(aeroplane=aeroplane).exists():
                aeroplane.delete()
        if not Crew.objects.filter(member1=person).exists() and not Crew.objects.filter(member2=person).exists():
            _delete_traccar_devices([person.app_tracking_id, person.simulator_tracking_id])
            person.delete()


def remove_test_flights(navigation_task, kinds=KINDS) -> int:
    """Deletes the test contestants of the task (all of them, or only of `kinds`) the way the application deletes any
    contestant, so that their scores, task summaries, team results and standings are cleaned by the same signals. The
    test pilots and teams go from the contest when no test contestant of it uses them any more. Returns how many
    contestants were removed."""
    with transaction.atomic():
        # Before anything is read, as creation does (which holds it already: the lock is then not waited for): two
        # removals in one contest otherwise each still see the other's contestant and both leave the shared team
        Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
        contestants = [c for c in _test_contestants(navigation_task) if _kind_of(c) in kinds]
        tracker_ids = {c.tracker_device_id for c in contestants}
        removed = _remove_contestants(contestants)
        _delete_traccar_devices(tracker_ids)
        _remove_unused_teams(navigation_task.contest)
    return removed


# ---------------------------------------------------------------------------------------------------------------------
# Creating
# ---------------------------------------------------------------------------------------------------------------------


def local_time_text(navigation_task, moment: datetime.datetime) -> str:
    """A time as the organiser reads it: in the contest's time zone, with its date, e.g. "06:00 on 27 December 2026
    (Europe/Oslo)". Seconds are shown only when there are any."""
    time_zone = navigation_task.contest.time_zone
    if isinstance(time_zone, str):
        time_zone = zoneinfo.ZoneInfo(time_zone)
    local = moment.astimezone(time_zone)
    clock = local.strftime("%H:%M:%S" if local.second else "%H:%M")
    return f"{clock} on {local.day} {local.strftime('%B %Y')} ({time_zone})"


def default_start_time(navigation_task) -> tuple[datetime.datetime, Optional[str]]:
    """The time of the starting point a flight gets unless the organiser gives one, as create_test_flights would use it
    (the task's start time, moved to the past when it is too recent to be scored), and a sentence saying why it is not
    the task's start time when it differs (None otherwise)."""
    start, moved = _in_the_past(navigation_task.start_time)
    note = None
    if moved:
        note = (
            f"The task starts at {local_time_text(navigation_task, navigation_task.start_time)}, which is in the future or too recent for a flight "
            "to be scored: the flights are scheduled for the time shown instead."
        )
    return start, note


def _starting_point_time(navigation_task, start_time) -> datetime.datetime:
    if start_time is None:
        return navigation_task.start_time
    if not isinstance(start_time, datetime.datetime):
        raise ValidationError("The start time must be a date and time.")
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=navigation_task.contest.time_zone)
    return start_time


# A track is scored as it was flown, in the order of its times, and a position that lies ahead of the clock is not
# processed before its time: a flight that has not been flown yet cannot be scored. A flight is therefore placed in the
# past: its starting point at least this long ago, enough for the longest flight of a task and the tracking window.
MINIMUM_AGE = datetime.timedelta(hours=3)


def _now() -> datetime.datetime:
    """The time of the clock (a function so that a test can hold it still)."""
    return datetime.datetime.now(datetime.timezone.utc)


def _in_the_past(
    starting_point_time: datetime.datetime,
    now: Optional[datetime.datetime] = None,
    flight_span: datetime.timedelta = datetime.timedelta(0),
):
    """(the starting point time to schedule the flight at, whether it had to be moved back). `flight_span` is how long a
    flight asked for explicitly lasts from its starting point (and from its take-off before it): the whole of it has to
    be in the past, and the starting point is at least that much before the minimum age."""
    latest = (now or _now()) - max(MINIMUM_AGE, flight_span)
    if starting_point_time > latest:
        return latest.replace(second=0, microsecond=0), True
    return starting_point_time, False


def create_test_flights(
    navigation_task: NavigationTask,
    *,
    perfect: bool,
    with_errors: bool,
    errors: Optional[list[dict]] = None,
    start_time: Optional[datetime.datetime] = None,
    air_speed: Optional[float] = None,
    seed: Optional[int] = None,
    created_by=None,
) -> dict:
    """Makes the requested test flights of the navigation task: one that flies perfectly (`perfect`) and/or one that
    makes the `errors` (`with_errors`), each a test contestant whose generated track is queued for scoring like an
    uploaded GPX file. `errors` are dicts with a `key` of available_errors and the values of its parameters by name.

    Test flights of the same kind that exist are removed first, so there is never more than one of each. Both flights
    use the same `seed` (made up when not given), so they fly the same declaration and route where the task has a choice.
    Raises ValidationError, in words for a person, when the request is not valid or the flight cannot be made; nothing
    is changed then. Returns what was made: the seed, the schedule and for each flight its contestant and what was chosen.
    """
    chosen = _check_request(navigation_task, perfect, with_errors, errors)
    requested_start = _starting_point_time(navigation_task, start_time)
    # A flight of an airborne time that is asked for ends that long after its take-off, and five minutes after that: the
    # end of it must not be ahead of the clock (positions that are are not scored before their time)
    airborne_minutes = (chosen.options.get("airborne_minutes") or 0) if chosen else 0
    span = datetime.timedelta(minutes=airborne_minutes + navigation_task.minutes_to_starting_point + 5)
    starting_point_time, moved_back = _in_the_past(requested_start, flight_span=span)
    speed = DEFAULT_AIR_SPEED_KT if air_speed is None else air_speed
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        raise ValidationError("The air speed must be a number of knots.") from None
    if not 20 <= speed <= 400:
        raise ValidationError("The air speed must be between 20 and 400 knots.")
    seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
    kinds = [kind for kind, wanted in ((PERFECT, perfect), (WITH_ERRORS, with_errors)) if wanted]
    include_points = chosen.include_points if chosen else []

    queued: list[tuple[int, str]] = []
    flights = []
    try:
        with transaction.atomic():
            # First of all, before anything is read: a second request for the same task waits here for this one to
            # finish, finds its flights and replaces them, instead of making flights of the same numbers beside them
            Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
            remove_test_flights(navigation_task, kinds)
            for kind in kinds:
                contestant = _create_contestant(navigation_task, kind, starting_point_time, speed)
                options = {"seed": seed, "include_points": include_points}
                if kind == WITH_ERRORS:
                    options["deviations"] = chosen.deviations
                    options.update(chosen.options)
                try:
                    flight = synthetic_flight_for(contestant, **options)
                except SyntheticFlightError as error:
                    raise ValidationError(str(error)) from error
                gpx = positions_to_gpx(flight.positions, name=f"Test flight {kind} {navigation_task.name}")
                queued.append((contestant.pk, gpx))
                flights.append(
                    {
                        "kind": kind,
                        "contestant_id": contestant.pk,
                        "contestant_number": contestant.contestant_number,
                        "name": str(contestant.team.crew.member1),
                        "choices": flight.lines(),
                        "summary": _flight_summary(kind, chosen, flight),
                        "notes": list(flight.notes),
                        "declaration_created": flight.declaration_created,
                    }
                )
    except SyntheticFlightError as error:
        raise ValidationError(str(error)) from error
    # After the commit: the task reads the contestant from the database
    for position, (contestant_pk, gpx) in enumerate(queued):
        try:
            import_gpx_track.apply_async((contestant_pk, gpx))
        except Exception as error:
            logger.exception("Could not queue the test flight track of contestant %s for scoring", contestant_pk)
            # The flights that were handed over are on their way (and may be running): only this one and those after it
            for pk, _ in queued[position:]:
                record_gpx_import_failure(pk, "The flight was made, but it could not be queued for scoring.")
            raise TestFlightsUnavailable(
                "The test flights were made, but they could not be queued for scoring because the background job "
                "service could not be reached. Try again in a minute; making them again replaces these."
            ) from error
    logger.info(
        "Test flights %s made for navigation task %s by %s",
        [f["kind"] for f in flights],
        navigation_task.pk,
        created_by,
    )
    notes = []
    if moved_back:
        notes.append(
            f"The start time {local_time_text(navigation_task, requested_start)} is in the future or too recent for a "
            f"flight to be scored: the flights are scheduled for {local_time_text(navigation_task, starting_point_time)} "
            "instead."
        )
    count = len(flights)
    return {
        "summary": (
            f"{'One test flight was' if count == 1 else f'{count} test flights were'} made, with the starting point at "
            f"{local_time_text(navigation_task, starting_point_time)} and an air speed of {_amount(speed)} knots. "
            "They are scored in the background like uploaded flights."
        ),
        "seed": seed,
        "start_time": starting_point_time,
        "start_time_requested": requested_start,
        "notes": notes,
        "air_speed": speed,
        "flights": flights,
    }


# ---------------------------------------------------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------------------------------------------------

QUEUED = "queued"
CALCULATOR_RUNNING = "calculator_running"
SCORED = "scored"
FAILED = "failed"


def test_flights_status(navigation_task) -> list[dict]:
    """The test contestants of the task and where each one is: `queued` (the track waits to be scored), `calculator_running`,
    `scored` (with the `score`) or `failed` (the import of the track raised: `failure` says so)."""
    status = []
    for contestant in _test_contestants(navigation_task).select_related("team__crew__member1"):
        track = ContestantTrack.objects.filter(contestant=contestant).first()
        failure = None
        if track is not None and track.calculator_finished:
            state = SCORED
        elif (failure := gpx_import_failure(contestant.pk)) is not None:
            state = FAILED
        elif is_calculator_running(contestant.pk) or (track is not None and track.calculator_started):
            state = CALCULATOR_RUNNING
        else:
            state = QUEUED
        status.append(
            {
                "kind": _kind_of(contestant),
                "contestant_id": contestant.pk,
                "contestant_number": contestant.contestant_number,
                "name": str(contestant.team.crew.member1),
                "state": state,
                "score": track.score if state == SCORED and track is not None else None,
                "failure": f"The flight could not be scored ({failure}). Make it again; if it keeps failing, ask the administrator."
                if state == FAILED
                else None,
                "takeoff_time": contestant.takeoff_time,
            }
        )
    return status
