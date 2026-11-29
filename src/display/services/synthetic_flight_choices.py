"""Choosing a synthetic flight for a contestant: what to fly, and what to declare, for every task type.

`synthetic_flight_for(contestant)` looks the contestant's task type up in the registry (display.utilities.task_types) and
hands over to the generator of that type (`GENERATORS`, keyed by the registry key). A generator returns the positions
of a flight that the task's calculators should score as a perfect one, and says what it chose. The track itself is made
by display.services.synthetic_flight, which has no Django dependency.

All random choices come from one `random.Random(seed)`, so the same seed gives the same flight and declaration for the
same task. Speeds are the contestant's air speed; wind is not taken into account.

`positions_to_gpx` writes a flight as a GPX track that the application's upload reads unchanged, and `score_flight`
puts it through the same code as an uploaded GPX file.
"""

import datetime
import itertools
import math
import random
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Sequence

import gpxpy
import gpxpy.gpx
from django.db import transaction

from display.services.synthetic_flight import (
    KNOT_IN_MS,
    Deviation,
    DeviationError,
    FlightTooLongError,
    Knot,
    Plan,
    SimPosition,
    circle_flight,
    duration_flight,
    generate_track,
    sample_plan,
)
from display.utilities.coordinate_utilities import Projector
from display.utilities.gate_definitions import CIRCLE_CENTER, CIRCLE_ENTRY, CIRCLE_EXIT, CIRCLE_START
from display.utilities.task_types import (
    ANR_CATALOGUE,
    CIRCLE,
    CONTRACT_NAVIGATION_TIME_CONTROLS,
    CURVE_NAVIGATION_TIME_ESTIMATION,
    DURATION,
    KNOWN_CIRCUIT,
    LEGACY_AIRSPORT_CHALLENGE,
    LEGACY_AIRSPORTS,
    LEGACY_ANR_CORRIDOR,
    LEGACY_LANDING,
    LEGACY_POKER,
    LEGACY_PRECISION,
    LIMITED_FUEL_TURNPOINT_HUNT,
    PRECISION_NAVIGATION,
    TURNPOINT_HUNT,
    UNKNOWN_LEGS,
    UNSPECIFIED_TASK_TYPE,
    TaskTypeDefinition,
    find_task_type_for,
)

DEFAULT_ALTITUDE_M = 1000.0
DEFAULT_CIRCLE_RADIUS_M = 500.0
RADIUS_LIMIT_MARGIN_M = 10.0
DEFAULT_AIRBORNE_MINUTES = 10.0
# The most catalogue points of a contract (2.A3) declaration made here: the ordering is searched exhaustively
# (n! * (n + 1) orders, 5040 for six points), where an ordinary flight has two or three.
MAXIMUM_CONTRACT_POINTS = 6
# The most approaches of the landing task: each is a rectangular pattern of a few minutes, and a flight has a limit
# (synthetic_flight.MAXIMUM_POSITIONS)
MAXIMUM_LANDING_ROUNDS = 50
# The pattern flown for the landing task and the legs to and from the gates of the duration task.
APPROACH_M = 1500.0
ROLL_OUT_M = 300.0
PATTERN_WIDTH_M = 800.0
PATTERN_LENGTH_AFTER_M = 1000.0
# A gate line is perpendicular to the inbound leg, so an aircraft that turns by more than 90 degrees exactly on a
# point touches the line and goes back without crossing it (a real one overflies the point). The flight carries on
# straight past every point where the turn is sharper than this (60 degrees is well under 90 and leaves the gentle
# turns of a normal route alone) before it turns to the next one: see synthetic_flight.build_plan.
OVERFLY_TURNS_DEG = 60.0


class SyntheticFlightError(ValueError):
    """The flight cannot be made, and why."""


@dataclass
class FlightOptions:
    """What the caller may ask for. Options that do not apply to the contestant's task type are ignored, except
    `deviations`, which are an error where they cannot apply."""

    seed: Optional[int] = None
    deviations: Sequence[Deviation] = ()
    redeclare: bool = False
    radius_m: Optional[float] = None
    direction: str = "left"
    airborne_minutes: Optional[float] = None
    altitude: float = DEFAULT_ALTITUDE_M
    rounds: int = 1
    # Contract (2.A3) and hunts: catalogue points the declaration must contain (a fresh declaration is chosen around them).
    include_points: Sequence[str] = ()
    # Circle (2.A7): the radius varies between (Rmin, Rmax) metres over the circle, and the circle is flown around a
    # point `centre_shift_m` beyond the centre along the run in (more than the radius: beside the centre).
    radius_range_m: Optional[tuple[float, float]] = None
    centre_shift_m: float = 0.0
    # Duration (2.B3): come to rest outside the landing area.
    landing_outside_area: bool = False
    # Poker run: the gates that are not flown through (their cards are not collected).
    skip_gates: Sequence[str] = ()


@dataclass
class SyntheticFlight:
    """A generated flight and what was chosen for it."""

    positions: list[SimPosition]
    task_type: str
    seed: int
    # Plain facts about the choice: values are strings, numbers, lists or dicts of those.
    choices: dict = field(default_factory=dict)
    # The declaration saved for the contestant by this call (None: none was made).
    declaration_created: Optional[dict] = None
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        """The choices as readable lines, for the command's output."""
        lines = [f"Task type: {self.task_type or 'unspecified'}", f"Seed: {self.seed}"]
        for key, value in self.choices.items():
            lines.append(f"{key.replace('_', ' ').capitalize()}: {value}")
        if self.declaration_created is not None:
            lines.append("Declaration: created and saved for the contestant")
        else:
            lines.append("Declaration: none created")
        lines.extend(f"Note: {note}" for note in self.notes)
        return lines


@dataclass
class _Context:
    contestant: object
    definition: TaskTypeDefinition
    options: FlightOptions
    rng: random.Random
    seed: int
    projector: Projector
    notes: list[str] = field(default_factory=list)

    @property
    def speed_ms(self) -> float:
        return float(self.contestant.air_speed) * KNOT_IN_MS

    @property
    def speed_kt(self) -> float:
        return float(self.contestant.air_speed)

    @property
    def start_time(self) -> datetime.datetime:
        """The time the starting point is planned for (the plan, not the adaptive-start placeholder)."""
        return self.contestant.takeoff_time + datetime.timedelta(minutes=self.contestant.minutes_to_starting_point)


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------


def _fresh(contestant):
    from display.models import Contestant

    return Contestant.objects.get(pk=contestant.pk)


def _stored_declaration(contestant) -> dict:
    """The contestant's saved valid declaration, read from the database (a cached relation may be stale)."""
    from display.models import ContestantTaskConfiguration

    configuration = ContestantTaskConfiguration.objects.filter(contestant=contestant, is_valid=True).first()
    return dict(configuration.declaration_payload or {}) if configuration else {}


def _declare(contestant, declaration_input: dict) -> dict:
    """Save a declaration the way the declaration page does: build the payload from the input, compile it."""
    from display.services.contestant_task_compiler import ContestantTaskCompiler

    compiler = ContestantTaskCompiler(contestant)
    payload = compiler.build_declaration_payload_from_input(declaration_input)
    configuration = compiler.compile(declaration_payload=payload, force=True)
    if not configuration.is_valid:
        raise SyntheticFlightError(
            "The declaration that was chosen is not valid for this task: " + "; ".join(configuration.validation_errors)
        )
    return payload


def _xy(projector: Projector, latitude: float, longitude: float) -> tuple[float, float]:
    point = projector.project_point(latitude, longitude)
    return point.projected_x, point.projected_y


def _latlon(projector: Projector, point: tuple[float, float]) -> tuple[float, float]:
    longitude, latitude = projector.from_projection.transform(point[0], point[1])
    return latitude, longitude


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _path_length(points: Sequence[tuple[float, float]]) -> float:
    return sum(_distance(a, b) for a, b in zip(points, points[1:]))


def _unit_vector(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    length = _distance(a, b)
    if length == 0:
        return 1.0, 0.0
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def _moved(point: tuple[float, float], direction: tuple[float, float], metres: float) -> tuple[float, float]:
    return point[0] + direction[0] * metres, point[1] + direction[1] * metres


def _whole_seconds(value: float) -> int:
    return int(math.ceil(value - 1e-9))


def _check_deviation_gates(deviations: Iterable[Deviation], valid_names: Sequence[str]):
    """An unknown gate name in a deviation is an error that lists the names that can be used."""
    for deviation in deviations:
        for attribute in ("gate", "leg"):
            name = getattr(deviation, attribute, None)
            if name is not None and name not in valid_names:
                raise SyntheticFlightError(
                    f"{name!r} is not a gate of this flight. The gates that can be used are: {', '.join(valid_names)}."
                )
        for name in getattr(deviation, "order", ()) or ():
            if name not in valid_names:
                raise SyntheticFlightError(
                    f"{name!r} is not a gate of this flight. The gates that can be used are: {', '.join(valid_names)}."
                )


def _refuse_deviations(context: _Context, what: str):
    if context.options.deviations:
        raise SyntheticFlightError(
            f"Deviations (late, miss, skip, offset) do not apply to {what}: there are no timed gates to deviate "
            "from. Make the flight without them."
        )


def _track_over(
    waypoints: Sequence, gate_times: dict, context: _Context, *, check_names: Optional[Sequence[str]] = None
) -> list[SimPosition]:
    names = [waypoint.name for waypoint in waypoints]
    _check_deviation_gates(context.options.deviations, check_names if check_names is not None else names)
    try:
        return generate_track(
            waypoints,
            gate_times,
            deviations=context.options.deviations,
            altitude=context.options.altitude,
            projector=context.projector,
            overfly_turns_deg=OVERFLY_TURNS_DEG,
        )
    except DeviationError as error:
        raise SyntheticFlightError(str(error)) from error
    except ValueError as error:
        raise SyntheticFlightError(f"The flight cannot be made: {error}") from error


def _plain_waypoint(name: str, latitude: float, longitude: float, width_nm: float = 1.0):
    from types import SimpleNamespace

    return SimpleNamespace(name=name, latitude=latitude, longitude=longitude, width=width_nm)


def _effective_waypoints(contestant) -> list:
    from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints

    return get_effective_route_waypoints(contestant.navigation_task, contestant=contestant)


def _isoformat_utc(value: datetime.datetime) -> str:
    return value.astimezone(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------------------------------------------------
# Gate-timed tasks
# ---------------------------------------------------------------------------------------------------------------------


def _gate_timed(contestant, context: _Context) -> SyntheticFlight:
    """Every gate of the contestant's effective route crossed at its expected time."""
    declaration_created = None
    if context.definition.declaration_required and (
        context.options.redeclare or "known_time_gate_predictions" not in _stored_declaration(contestant)
    ):
        # 2.A1 and 2.A2 are not scored without the times the crew predicted: predict the scheduled ones.
        from display.services.contestant_task_compiler import ContestantTaskCompiler

        points = ContestantTaskCompiler(contestant).declaration_form().get("time_points", [])
        scheduled = contestant.gate_times
        missing = [name for name in points if name not in scheduled]
        if missing:
            raise SyntheticFlightError(f"The scheduled time of {', '.join(missing)} is not known.")
        declaration_created = _declare(
            contestant,
            {"known_time_gate_predictions": {name: _isoformat_utc(scheduled[name]) for name in points}},
        )
        contestant = _fresh(contestant)
    waypoints = _effective_waypoints(contestant)
    gate_times = contestant.gate_times
    timed = [waypoint.name for waypoint in waypoints if waypoint.name in gate_times]
    if len(timed) < 2:
        raise SyntheticFlightError("The route needs at least two gates with an expected time to fly over.")
    track = _track_over(waypoints, gate_times, context)
    choices = {
        "gates": [waypoint.name for waypoint in waypoints],
        "gate_times": {name: gate_times[name].isoformat() for name in timed},
    }
    return SyntheticFlight(track, context.definition.key, context.seed, choices, declaration_created)


# ---------------------------------------------------------------------------------------------------------------------
# Contract navigation (2.A3)
# ---------------------------------------------------------------------------------------------------------------------


def _catalogue_points(contestant, projector: Projector) -> dict[str, tuple[float, float]]:
    """The catalogue turn points of the task by name, in the metric frame of `projector`."""
    editable_route = contestant.navigation_task.editable_route
    points = {}
    for feature in editable_route.get_catalogue_turnpoints() if editable_route else []:
        name = feature["properties"].get("name")
        longitude, latitude = feature["geometry"]["coordinates"][:2]
        if name:
            points[name] = _xy(projector, latitude, longitude)
    return points


def _sample_points(available: Sequence[str], count: int, include: Sequence[str], rng: random.Random) -> list[str]:
    """`count` of `available` at random, always with the names in `include` (so more than `count` if need be)."""
    unknown = [name for name in include if name not in available]
    if unknown:
        raise SyntheticFlightError(
            f"{', '.join(map(repr, unknown))} is not a catalogue point of this task. "
            f"The points that can be used are: {', '.join(sorted(available))}."
        )
    forced = list(dict.fromkeys(include))
    others = [name for name in sorted(available) if name not in forced]
    missing = max(0, min(count, len(available)) - len(forced))
    return forced + rng.sample(others, min(missing, len(others)))


def _choose_contract_sequence(
    sp: tuple[float, float],
    mp: tuple[float, float],
    fp: tuple[float, float],
    points: dict[str, tuple[float, float]],
    rng: random.Random,
    include: Sequence[str] = (),
) -> tuple[list[str], list[str], float, float]:
    """A random subset of 2 or 3 points (fewer if the catalogue has fewer), placed before and after MP and ordered so
    that the longer of the two halves is as short as possible (the period T is the same for both), then the whole path.
    Returns the points before MP, the points after MP and the lengths of the two halves."""
    count = min(rng.choice([2, 3]), len(points))
    chosen = _sample_points(sorted(points), count, include, rng)
    count = len(chosen)
    if count > MAXIMUM_CONTRACT_POINTS:
        # The search tries every split into before and after MP and every order of each half: (count + 1)! of them
        raise SyntheticFlightError(
            f"A contract flight can be made over at most {MAXIMUM_CONTRACT_POINTS} catalogue points, {count} were "
            "asked for."
        )
    best = None
    for mask in range(2**count):
        before_names = [name for index, name in enumerate(chosen) if mask >> index & 1]
        after_names = [name for index, name in enumerate(chosen) if not mask >> index & 1]
        for before in itertools.permutations(before_names):
            for after in itertools.permutations(after_names):
                first = _path_length([sp, *(points[name] for name in before), mp])
                second = _path_length([mp, *(points[name] for name in after), fp])
                key = (max(first, second), first + second)
                if best is None or key < best[0]:
                    best = (key, list(before), list(after), first, second)
    return best[1], best[2], best[3], best[4]


def _contract(contestant, context: _Context) -> SyntheticFlight:
    declaration_created = None
    choices: dict = {}
    declaration = _stored_declaration(contestant)
    has_declaration = bool(declaration.get("declared_sequence")) and declaration.get("declared_t_seconds")
    if context.options.redeclare or not has_declaration:
        waypoints = contestant.navigation_task.route.waypoints
        if len(waypoints) < 3:
            raise SyntheticFlightError("The route of a contract navigation task needs SP, MP and FP.")
        sp, mp, fp = (
            _xy(context.projector, w.latitude, w.longitude) for w in (waypoints[0], waypoints[1], waypoints[-1])
        )
        points = _catalogue_points(contestant, context.projector)
        if not points:
            raise SyntheticFlightError("The task has no catalogue turn points to declare.")
        before, after, first, second = _choose_contract_sequence(
            sp, mp, fp, points, context.rng, context.options.include_points
        )
        t_seconds = _whole_seconds(max(first, second) / context.speed_ms)
        sequence = [*before, "MP", *after, "FP"]
        declaration_created = _declare(contestant, {"declared_sequence": sequence, "declared_t_seconds": t_seconds})
        contestant = _fresh(contestant)
        choices["declared_t_seconds"] = t_seconds
    else:
        sequence = declaration["declared_sequence"]
        choices["declared_t_seconds"] = declaration["declared_t_seconds"]
        choices["declaration"] = "the contestant's existing declaration"
    choices["declared_sequence"] = sequence
    # Read the compiled route and times from the database: the declaration just saved changed both.
    contestant = _fresh(contestant)
    track = _track_over(_effective_waypoints(contestant), contestant.gate_times, context)
    choices["gate_times"] = {
        name: time.isoformat() for name, time in contestant.gate_times.items() if name in ("SP", "MP", "FP")
    }
    return SyntheticFlight(track, context.definition.key, context.seed, choices, declaration_created)


# ---------------------------------------------------------------------------------------------------------------------
# Turnpoint hunts (2.A6, 2.B2)
# ---------------------------------------------------------------------------------------------------------------------


def _hunt_points(contestant, projector: Projector) -> tuple[dict, dict]:
    """(compulsory timed points, free targets) of the task by name, as metric points."""
    editable_route = contestant.navigation_task.editable_route
    compulsory, targets = {}, {}
    if editable_route is None:
        return compulsory, targets
    for feature in editable_route.get_known_time_gates():
        longitude, latitude = feature["geometry"]["coordinates"][:2]
        compulsory[feature["properties"]["name"]] = _xy(projector, latitude, longitude)
    targets.update(_catalogue_points(contestant, projector))
    return compulsory, targets


def _insert_targets(
    order: list[str],
    positions: dict[str, tuple[float, float]],
    available: Sequence[str],
    count: int,
    rng: random.Random,
    include: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    """`count` random targets of `available` (and those named in `include`) put into `order` (the compulsory points, in
    flight order), each between the first and the last point where it adds least to the path. Returns the new order and
    the targets."""
    chosen = _sample_points(sorted(available), count, include, rng)
    candidate = list(order)
    for name in chosen:
        costs = []
        for index in range(1, len(candidate)):
            before, after = positions[candidate[index - 1]], positions[candidate[index]]
            costs.append(
                (
                    _distance(before, positions[name]) + _distance(positions[name], after) - _distance(before, after),
                    index,
                )
            )
        candidate.insert(min(costs)[1], name)
    return candidate, chosen


def _choose_hunt_order(
    compulsory: dict[str, tuple[float, float]],
    targets: dict[str, tuple[float, float]],
    count: int,
    rng: random.Random,
    include: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    """The compulsory points in the order that makes the shortest path, and `count` random free targets each put
    between the first and the last compulsory point. Returns the flown order and the names of the targets."""
    best = min(
        itertools.permutations(sorted(compulsory)), key=lambda order: _path_length([compulsory[n] for n in order])
    )
    return _insert_targets(list(best), {**compulsory, **targets}, sorted(targets), count, rng, include)


def _hunt(contestant, context: _Context) -> SyntheticFlight:
    from dateutil import parser as date_parser

    declaration = _stored_declaration(contestant)
    existing_times = declaration.get("compulsory_point_times") or {}
    has_declaration = len(existing_times) >= 3
    declaration_created = None
    choices: dict = {}
    sequence_declared = context.definition.key == TURNPOINT_HUNT
    if context.options.redeclare or not has_declaration:
        compulsory, targets = _hunt_points(contestant, context.projector)
        if len(compulsory) != 3:
            raise SyntheticFlightError(f"The task needs three compulsory timed points, it has {len(compulsory)}.")
        if not targets:
            raise SyntheticFlightError("The task has no free catalogue targets to fly.")
        count = context.rng.choice([2, 3])
        while True:
            order, chosen = _choose_hunt_order(compulsory, targets, count, context.rng, context.options.include_points)
            positions = {**compulsory, **targets}
            lengths = [0.0]
            for a, b in zip(order, order[1:]):
                lengths.append(lengths[-1] + _distance(positions[a], positions[b]))
            start = context.start_time
            times = {
                name: start + datetime.timedelta(seconds=_whole_seconds(length / context.speed_ms))
                for name, length in zip(order, lengths)
                if name in compulsory
            }
            deadline_minutes = contestant.navigation_task.scorecard.maximum_task_duration_minutes
            deadline = (
                contestant.takeoff_time + datetime.timedelta(minutes=deadline_minutes) if deadline_minutes else None
            )
            if deadline is None or max(times.values()) <= deadline or not chosen:
                break
            count = len(chosen) - 1  # drop a target until the flight ends inside the maximum duration
            if count < len(set(context.options.include_points)):
                raise SyntheticFlightError(
                    "The flight over the points asked for is longer than the task's maximum duration."
                )
        ordered = sorted(times.items(), key=lambda item: item[1])
        for (_, first), (name, second) in zip(ordered, ordered[1:]):
            if second <= first:
                times[name] = first + datetime.timedelta(seconds=1)
        declaration_input = {"compulsory_point_times": {name: _isoformat_utc(time) for name, time in times.items()}}
        if sequence_declared:
            declaration_input["declared_sequence"] = order
        declaration_created = _declare(contestant, declaration_input)
        contestant = _fresh(contestant)
        choices["free_targets"] = chosen
        flown = order
        compulsory_times = times
    else:
        compulsory_times = {name: date_parser.parse(value) for name, value in existing_times.items()}
        flown = None
        choices["declaration"] = "the contestant's existing declaration"
    contestant = _fresh(contestant)
    waypoints = _effective_waypoints(contestant)
    by_name = {waypoint.name: waypoint for waypoint in waypoints}
    declared_sequence = [
        name for name in _stored_declaration(contestant).get("declared_sequence", []) if name in by_name
    ]
    if flown is None:
        if declared_sequence:
            flown = declared_sequence
        else:
            # Declared times only: fly the compulsory points in time order and pick targets among those the task scores.
            compulsory, _ = _hunt_points(contestant, context.projector)
            targets = [name for name in by_name if name not in compulsory_times]
            positions = {
                name: _xy(context.projector, by_name[name].latitude, by_name[name].longitude) for name in by_name
            }
            ordered = sorted(compulsory_times, key=lambda name: compulsory_times[name])
            if targets:
                flown, chosen = _insert_targets(
                    ordered, positions, targets, context.rng.choice([2, 3]), context.rng, context.options.include_points
                )
                choices["free_targets"] = chosen
            else:
                flown = ordered
                context.notes.append(
                    "The declaration has no sequence, so no free target is scored; only the timed points are flown."
                )
    missing = [name for name in flown if name not in by_name]
    if missing:
        raise SyntheticFlightError(f"{', '.join(missing)} is not a scored point of this contestant's route.")
    track = _track_over([by_name[name] for name in flown], dict(compulsory_times), context)
    choices["flown_order"] = flown
    choices["declared_times"] = {
        name: time.isoformat() for name, time in sorted(compulsory_times.items(), key=lambda i: i[1])
    }
    if sequence_declared:
        choices["declared_sequence"] = declared_sequence or flown
    return SyntheticFlight(track, context.definition.key, context.seed, choices, declaration_created)


# ---------------------------------------------------------------------------------------------------------------------
# Circle (2.A7)
# ---------------------------------------------------------------------------------------------------------------------


def _segment_crossing(
    first: tuple[float, float], second: tuple[float, float], third: tuple[float, float], fourth: tuple[float, float]
) -> Optional[tuple[float, float]]:
    """The point where the segment first-second crosses the segment third-fourth, None where they do not cross."""
    d1, d2 = (second[0] - first[0], second[1] - first[1]), (fourth[0] - third[0], fourth[1] - third[1])
    denominator = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(denominator) < 1e-12:
        return None
    offset = (third[0] - first[0], third[1] - first[1])
    along_first = (offset[0] * d2[1] - offset[1] * d2[0]) / denominator
    along_third = (offset[0] * d1[1] - offset[1] * d1[0]) / denominator
    if not (0.0 <= along_first <= 1.0 and 0.0 <= along_third <= 1.0):
        return None
    return first[0] + along_first * d1[0], first[1] + along_first * d1[1]


def _gate_segment(gate, projector: Projector) -> Optional[tuple[tuple[float, float], tuple[float, float]]]:
    line = getattr(gate, "gate_line", None) or []
    if len(line) != 2:
        return None
    return _xy(projector, line[0][0], line[0][1]), _xy(projector, line[1][0], line[1][1])


def _check_exit_gate(markers: dict, context: _Context, *, highest: float, lowest: float, shift: float):
    """Refuse a circle that crosses the gate of the exit marker WP: the scorer ends the circle at that gate, so the
    scored arc is cut short (circle_incomplete_scored_arc), or the circle is disqualified when it is not entered yet."""
    projector = context.projector
    exit_gate = _gate_segment(markers[CIRCLE_EXIT], projector)
    if not exit_gate:
        return
    start, centre = markers[CIRCLE_START], markers[CIRCLE_CENTER]
    sp, cm = _xy(projector, start.latitude, start.longitude), _xy(projector, centre.latitude, centre.longitude)
    middle = _moved(cm, _unit_vector(sp, cm), shift)
    a, b = exit_gate
    span = (b[0] - a[0], b[1] - a[1])
    along = ((middle[0] - a[0]) * span[0] + (middle[1] - a[1]) * span[1]) / (span[0] ** 2 + span[1] ** 2)
    along = max(0.0, min(1.0, along))
    nearest = _distance(middle, (a[0] + along * span[0], a[1] + along * span[1]))
    furthest = max(_distance(middle, a), _distance(middle, b))
    if nearest < highest and furthest > lowest:
        raise SyntheticFlightError(
            f"The gate of the exit marker {markers[CIRCLE_EXIT].name} crosses the circle ({nearest:.0f} m from the "
            f"middle of the circle at the nearest, the radius is up to {highest:g} m): the scoring ends the circle "
            "when that gate is crossed, so the scored 360 degrees are never completed. Move the exit marker further "
            "from the centre."
        )


def _check_entry_gate(markers: dict, context: _Context, track: Sequence[SimPosition], radius_minimum_m: float):
    """Refuse a route whose entry gate the flight crosses where the scorer takes the entry for one not flown over SP
    and CM (and disqualifies the circle, whatever is flown): the gate of the entry marker X crossed on the straight
    run in or in the first 45 degrees around CM is judged as the straight entry, which has to be along SP and CM and
    within 75 m of CM. This follows CircleCalculator.on_gate_passed and _is_valid_straight_entry on the track."""
    from display.calculators.circle_calculator import (
        ENTRY_BEARING_TOLERANCE_DEG,
        ENTRY_CENTRE_DISTANCE_M,
        MINIMUM_TRACKING_RADIUS_M,
        STRAIGHT_RUN_MAXIMUM_PROGRESS_DEG,
    )

    projector = context.projector
    gate = _gate_segment(markers[CIRCLE_ENTRY], projector)
    if not gate:
        return
    start, centre, entry = markers[CIRCLE_START], markers[CIRCLE_CENTER], markers[CIRCLE_ENTRY]
    sp, cm = _xy(projector, start.latitude, start.longitude), _xy(projector, centre.latitude, centre.longitude)
    approach = _unit_vector(sp, cm)
    points = [_xy(projector, position.latitude, position.longitude) for position in track]
    started = next(
        (i for i, p in enumerate(points) if (p[0] - sp[0]) * approach[0] + (p[1] - sp[1]) * approach[1] >= 0), None
    )
    if started is None:
        return

    def angle(point):  # counter-clockwise from the run in, around CM
        x, y = point[0] - cm[0], point[1] - cm[1]
        return math.degrees(math.atan2(approach[0] * y - approach[1] * x, x * approach[0] + y * approach[1]))

    tracking_radius = min(MINIMUM_TRACKING_RADIUS_M, radius_minimum_m / 2.0)
    progress = tracking_from = previous_angle = None
    for index in range(started, len(points) - 1):
        point = points[index]
        x, y = point[0] - cm[0], point[1] - cm[1]
        if progress is None:
            if x * approach[0] + y * approach[1] > 0 and math.hypot(x, y) >= tracking_radius:
                progress = tracking_from = previous_angle = angle(point)
        elif math.hypot(x, y) >= 1.0:
            current = angle(point)
            progress += (current - previous_angle + 180.0) % 360.0 - 180.0
            previous_angle = current
        crossing = _segment_crossing(point, points[index + 1], *gate)
        if crossing is None:
            continue
        if progress is not None and abs(progress - tracking_from) > STRAIGHT_RUN_MAXIMUM_PROGRESS_DEG:
            return  # crossed on the circle: judged from the track, not as the straight entry
        entered_at = points[index + 1]
        run = (entered_at[0] - points[started][0], entered_at[1] - points[started][1])
        bearing = math.degrees(math.atan2(run[0], run[1]))
        wanted = math.degrees(math.atan2(approach[0], approach[1]))
        off = abs((bearing - wanted + 180.0) % 360.0 - 180.0)
        s0 = points[started]
        length = math.hypot(*run)
        if length > 0 and (cm[0] - s0[0]) * run[0] + (cm[1] - s0[1]) * run[1] > length**2:
            miss = _distance(entered_at, cm)  # CM lies beyond the entry position
        elif length > 0:
            miss = abs((cm[0] - s0[0]) * run[1] - (cm[1] - s0[1]) * run[0]) / length
        else:
            miss = _distance(s0, cm)
        if off > ENTRY_BEARING_TOLERANCE_DEG or miss > ENTRY_CENTRE_DISTANCE_M:
            raise SyntheticFlightError(
                f"The gate of the entry marker {entry.name} is crossed {_distance(entered_at, cm):.0f} m from "
                f"{centre.name} on the straight run in, before the circle is under way: the scoring takes that for "
                f"an entry not flown over {start.name} and {centre.name} ({miss:.0f} m from {centre.name}, "
                f"{off:.0f} degrees off the line), whatever is flown. Move the entry marker so that its gate is "
                f"crossed within {ENTRY_CENTRE_DISTANCE_M:g} m of {centre.name} along the run in, or after the "
                f"first {STRAIGHT_RUN_MAXIMUM_PROGRESS_DEG:g} degrees of the circle."
            )
        return


def _circle(contestant, context: _Context) -> SyntheticFlight:
    _refuse_deviations(context, "the circle")
    from display.utilities.cima_scoring_config import CimaScoringConfig

    markers = {waypoint.type: waypoint for waypoint in _effective_waypoints(contestant)}
    missing = [kind for kind in (CIRCLE_START, CIRCLE_ENTRY, CIRCLE_CENTER, CIRCLE_EXIT) if kind not in markers]
    if missing:
        raise SyntheticFlightError(f"The route lacks the circle markers: {', '.join(missing)}.")
    config = CimaScoringConfig.from_scorecard(contestant.navigation_task.scorecard)
    radius_range = context.options.radius_range_m
    if radius_range is not None:
        rmin, rmax = float(radius_range[0]), float(radius_range[1])
        if not 0 < rmin <= rmax:
            raise SyntheticFlightError("Rmin must be above zero and not above Rmax.")
        middle, amplitude = (rmin + rmax) / 2.0, (rmax - rmin) / 2.0

        def radius(angle):
            # One whole period every 360 degrees, so any full turn of the circle has exactly this Rmin and Rmax
            return middle + amplitude * math.cos(math.radians(angle))

        lowest, highest = rmin, rmax
    elif context.options.radius_m is None:
        # A margin inside the limits: the samples are a second apart, so the flown circle is a polygon that dips a
        # fraction of a metre inside its radius and a radius exactly at the limit would be flown outside it.
        radius = lowest = highest = min(
            max(DEFAULT_CIRCLE_RADIUS_M, config.circle_radius_min_m + RADIUS_LIMIT_MARGIN_M),
            config.circle_radius_max_m - RADIUS_LIMIT_MARGIN_M,
        )
    else:
        radius = lowest = highest = float(context.options.radius_m)
    if context.options.direction not in ("left", "right"):
        raise SyntheticFlightError("The direction must be left or right.")
    start, centre, exit_ = markers[CIRCLE_START], markers[CIRCLE_CENTER], markers[CIRCLE_EXIT]
    # The sweep of circle_flight (810 degrees from the run in) needs no adjusting to where the entry marker X lies: the
    # scorer starts the scored arc at the first crossing of the line through CM and X (either way) after the first 170
    # degrees, which is before 350 degrees whatever the bearing of X, and ends it 360 degrees later, before 710.
    # The route is checked for a circle that is meant to score, not for one that is penalised anyway (a radius outside
    # the limits, clockwise, beside the centre), which is flown as asked
    scoring = (
        config.circle_radius_min_m <= lowest
        and highest <= config.circle_radius_max_m
        and context.options.direction == "left"
        and context.options.centre_shift_m <= highest
    )
    if scoring:
        _check_exit_gate(markers, context, highest=highest, lowest=lowest, shift=context.options.centre_shift_m)
    gate_times = contestant.gate_times
    start_time = gate_times.get(start.name) or context.start_time
    track = circle_flight(
        (start.latitude, start.longitude),
        (centre.latitude, centre.longitude),
        (exit_.latitude, exit_.longitude),
        start_time=start_time,
        direction=context.options.direction,
        radius_m=radius,
        centre_shift_m=context.options.centre_shift_m,
        speed_kt=context.speed_kt,
        altitude=context.options.altitude,
    )
    if scoring:
        _check_entry_gate(markers, context, track, config.circle_radius_min_m)
    if not config.circle_radius_min_m <= lowest or not highest <= config.circle_radius_max_m:
        context.notes.append(
            f"The radius {lowest:g}-{highest:g} m is outside the scorecard's {config.circle_radius_min_m:g}-"
            f"{config.circle_radius_max_m:g} m, so the circle will be penalised."
        )
    if context.options.direction == "right":
        context.notes.append("A circle flown to the right is penalised as a clockwise circle.")
    if context.options.centre_shift_m > highest:
        context.notes.append("The circle is flown beside the centre, which is penalised.")
    choices = {
        "radius_m": lowest if lowest == highest else f"{lowest:g}-{highest:g}",
        "direction": context.options.direction,
        "altitude_m": context.options.altitude,
        "markers": {kind: markers[kind].name for kind in (CIRCLE_START, CIRCLE_ENTRY, CIRCLE_CENTER, CIRCLE_EXIT)},
        "start_time": start_time.isoformat(),
    }
    return SyntheticFlight(track, context.definition.key, context.seed, choices)


# ---------------------------------------------------------------------------------------------------------------------
# Duration (2.B3)
# ---------------------------------------------------------------------------------------------------------------------


def _gate_frame(gate, projector: Projector) -> tuple[tuple[float, float], tuple[float, float]]:
    """The middle of a gate line and the unit vector across it (one of the two possible directions)."""
    (lat1, lon1), (lat2, lon2) = gate.gate_line
    first, second = _xy(projector, lat1, lon1), _xy(projector, lat2, lon2)
    middle = ((first[0] + second[0]) / 2, (first[1] + second[1]) / 2)
    along = _unit_vector(first, second)
    return middle, (along[1], -along[0])


def _towards(normal: tuple[float, float], origin: tuple[float, float], target: Optional[tuple[float, float]]):
    """`normal` turned to point from `origin` towards `target` (unchanged without a target)."""
    if target is None:
        return normal
    return (
        normal
        if normal[0] * (target[0] - origin[0]) + normal[1] * (target[1] - origin[1]) >= 0
        else (-normal[0], -normal[1])
    )


def _landing_area_ring(contestant, projector: Projector) -> list[tuple[float, float]]:
    """The corners of the landing area (the first landing area polygon of the task) as metric points, empty without one."""
    ring = None
    from display.models import ContestantTaskConfiguration

    configuration = ContestantTaskConfiguration.objects.filter(contestant=contestant, is_valid=True).first()
    if configuration:
        ring = ((configuration.compiled_effective_route_payload or {}).get("duration_review") or {}).get(
            "duration_landing_area_polygon"
        )
    if not ring and contestant.navigation_task.editable_route:
        polygons = contestant.navigation_task.editable_route.get_duration_landing_area_polygons()
        if polygons:
            ring = polygons[0].get("geometry", {}).get("coordinates", [[]])[0]
    if not ring:
        return []
    points = [_xy(projector, point[1], point[0]) for point in ring]
    if len(points) > 1 and points[0] == points[-1]:
        points = points[:-1]
    return points


def _interior_point(ring: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """A point inside the polygon `ring`: the average of its corners when that is inside (the middle of a rectangle),
    otherwise the middle of the widest stretch inside the polygon along a horizontal line through it (the average of
    the corners of a concave area, a U for one, may lie outside it)."""
    average = sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
    if _inside(average, ring):
        return average
    low, high = min(p[1] for p in ring), max(p[1] for p in ring)
    best = None
    for fraction in (0.5, 0.25, 0.75, 0.1, 0.9, 0.4, 0.6, 0.33, 0.67):
        y = low + fraction * (high - low)
        crossings = sorted(
            x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            for (x1, y1), (x2, y2) in zip(ring, [*ring[1:], ring[0]])
            if (y1 > y) != (y2 > y)
        )
        for left, right in zip(crossings[0::2], crossings[1::2]):
            if best is None or right - left > best[0]:
                best = (right - left, ((left + right) / 2.0, y))
        if best is not None and best[0] > 0:
            return best[1]
    return average


def _landing_area_centre(contestant, projector: Projector) -> Optional[tuple[float, float]]:
    points = _landing_area_ring(contestant, projector)
    if not points:
        return None
    return _interior_point(points)


def _inside(point: tuple[float, float], ring: Sequence[tuple[float, float]]) -> bool:
    """Whether `point` is inside the polygon `ring` (ray casting)."""
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, [*ring[1:], ring[0]]):
        if (y1 > point[1]) != (y2 > point[1]) and point[0] < (x2 - x1) * (point[1] - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _outside_the_area(
    point: tuple[float, float], direction: tuple[float, float], ring: Sequence[tuple[float, float]]
) -> tuple[float, float]:
    """`point`, or the first point beyond it on `direction` (in steps of 250 m, a margin of 150 m more) that is outside
    the landing area."""
    candidate = point
    for _ in range(80):
        if not _inside(candidate, ring):
            beyond = _moved(candidate, direction, 150.0)
            if not _inside(beyond, ring):
                return beyond
            candidate = beyond  # the margin took the stop into another part of the area (a concave one): go on
            continue
        candidate = _moved(candidate, direction, 250.0)
    raise SyntheticFlightError("No point outside the landing area could be found to land at.")


def _default_airborne_minutes(contestant) -> float:
    minutes = DEFAULT_AIRBORNE_MINUTES
    maximum = contestant.navigation_task.scorecard.maximum_task_duration_minutes
    if maximum:
        minutes = min(minutes, max(1.0, float(maximum) - 1.0))
    window = (contestant.finished_by_time - contestant.takeoff_time).total_seconds() / 60.0
    return max(1.0, min(minutes, window - 5.0))


def _duration(contestant, context: _Context) -> SyntheticFlight:
    _refuse_deviations(context, "the duration task")
    route = contestant.navigation_task.route
    projector = context.projector
    speed = context.speed_ms
    minutes = context.options.airborne_minutes
    airborne_s = 60.0 * (_default_airborne_minutes(contestant) if minutes is None else minutes)
    if airborne_s <= 0:
        raise SyntheticFlightError("The airborne time must be longer than zero.")
    takeoff_gate = route.takeoff_gates[0] if route.takeoff_gates else None
    landing_gate = route.landing_gates[0] if route.landing_gates else None
    area_centre = _landing_area_centre(contestant, projector)
    if takeoff_gate is None and landing_gate is None and area_centre is None:
        raise SyntheticFlightError("The route has no take-off gate, landing gate or landing area to fly between.")

    # The landing: where the aircraft comes to rest (L), and the gate crossed on the way in (cL, approached from A).
    landing_gate_centre = landing_normal = approach = None
    stop = area_centre
    if landing_gate is not None:
        landing_gate_centre, landing_normal = _gate_frame(landing_gate, projector)
        landing_normal = _towards(landing_normal, landing_gate_centre, area_centre)
        if stop is None or _distance(stop, landing_gate_centre) > 4000.0:
            if stop is not None:
                context.notes.append(
                    "The landing area is too far beyond the landing gate to roll out to: the landing is outside it."
                )
            stop = _moved(landing_gate_centre, landing_normal, ROLL_OUT_M)
        approach = _moved(landing_gate_centre, landing_normal, -APPROACH_M)
    takeoff_gate_centre = takeoff_normal = None
    if takeoff_gate is not None:
        takeoff_gate_centre, takeoff_normal = _gate_frame(takeoff_gate, projector)
        takeoff_normal = _towards(takeoff_normal, takeoff_gate_centre, stop or landing_gate_centre)
    if stop is None:
        stop = _moved(takeoff_gate_centre, takeoff_normal, 3000.0)
    if context.options.landing_outside_area:
        ring = _landing_area_ring(contestant, projector)
        if not ring:
            raise SyntheticFlightError("The task has no landing area to land outside of.")
        # Straight on beyond the landing gate (or, without one, the way the take-off gate points) until clear of the area
        outside_direction = landing_normal or takeoff_normal or (1.0, 0.0)
        if _inside(stop, ring):
            stop = _outside_the_area(stop, outside_direction, ring)
        context.notes.append("The aircraft comes to rest outside the landing area, which is penalised.")

    length_needed = speed * airborne_s
    if takeoff_gate is not None:
        start = _moved(takeoff_gate_centre, takeoff_normal, -150.0)
        after_takeoff = _moved(takeoff_gate_centre, takeoff_normal, 400.0)
        before_leg = [start, takeoff_gate_centre, after_takeoff]
        timed_start_leg = 400.0  # the duration is measured from the take-off gate
    else:
        # No take-off gate: the duration runs from the first fast sample, the start. It is placed west of the way in,
        # half the distance to fly from it, and the detour below makes up the rest.
        way_in = approach or stop
        start = (way_in[0] - 0.5 * length_needed, way_in[1])
        after_takeoff = start
        before_leg = [start]
        timed_start_leg = 0.0
    if landing_gate is not None:
        timed_end_leg = APPROACH_M  # the duration is measured to the landing gate
        after_leg = [approach, landing_gate_centre, stop]
        way_in = approach
    else:
        timed_end_leg = 0.0
        after_leg = [stop]
        way_in = stop
    needed = length_needed - timed_start_leg - timed_end_leg
    straight = _distance(after_takeoff, way_in)
    middle: list[tuple[float, float]] = []
    flight_speed = speed
    if needed > straight + 1.0:
        # An isosceles detour between the end of the take-off and the way in makes the path as long as the airborne
        # time at the air speed needs.
        direction = _unit_vector(after_takeoff, way_in)
        height = math.sqrt((needed / 2.0) ** 2 - (straight / 2.0) ** 2)
        mid = ((after_takeoff[0] + way_in[0]) / 2, (after_takeoff[1] + way_in[1]) / 2)
        middle = [_moved(mid, (-direction[1], direction[0]), height)]
    elif needed > 0 and straight > 0:
        flight_speed = (straight + timed_start_leg + timed_end_leg) / airborne_s
        context.notes.append(
            f"The gates are far apart: the flight is made at {flight_speed / KNOT_IN_MS:.0f} kt to fit the airborne time."
        )
    else:
        raise SyntheticFlightError("The airborne time is too short for the distance between the gates.")
    chain = [*before_leg[:-1], after_takeoff, *middle, *after_leg]
    total_airborne_s = _path_length(chain) / flight_speed
    # duration_flight's take-off time is when the aircraft starts to move; with a take-off gate the contestant's take-off
    # time is when it crosses the gate.
    takeoff_time = contestant.takeoff_time - datetime.timedelta(
        seconds=150.0 / flight_speed if takeoff_gate is not None else 0.0
    )
    track = duration_flight(
        _latlon(projector, chain[0]),
        _latlon(projector, chain[-1]),
        takeoff_time=takeoff_time,
        airborne_s=total_airborne_s,
        altitude=context.options.altitude,
        via=[_latlon(projector, point) for point in chain[1:-1]],
    )
    choices = {
        "airborne_minutes": airborne_s / 60.0,
        "take_off": "the take-off gate" if takeoff_gate is not None else "inferred from the speed",
        "landing": "the landing gate" if landing_gate is not None else "inferred from the speed",
        "landing_in_area": "no area"
        if area_centre is None
        else "yes"
        if _inside(stop, _landing_area_ring(contestant, projector))
        else "no",
        "speed_kt": flight_speed / KNOT_IN_MS,
    }
    return SyntheticFlight(track, context.definition.key, context.seed, choices)


# ---------------------------------------------------------------------------------------------------------------------
# Poker run
# ---------------------------------------------------------------------------------------------------------------------


POKER_CLEARANCE_M = 100.0


def _gate_radius(gate, projector: Projector) -> float:
    """The distance from the middle of a gate within which the poker run gives its card: half the gate line."""
    line = _gate_segment(gate, projector)
    if line:
        return _distance(*line) / 2.0
    return float(getattr(gate, "width", 1.0) or 1.0) * 1852.0 / 2.0


def _nearest_on_segment(
    point: tuple[float, float], first: tuple[float, float], second: tuple[float, float]
) -> tuple[float, tuple[float, float]]:
    """(the distance, the nearest point) from `point` to the segment first-second."""
    span = (second[0] - first[0], second[1] - first[1])
    length_squared = span[0] ** 2 + span[1] ** 2
    along = 0.0
    if length_squared:
        along = ((point[0] - first[0]) * span[0] + (point[1] - first[1]) * span[1]) / length_squared
    along = max(0.0, min(1.0, along))
    nearest = (first[0] + along * span[0], first[1] + along * span[1])
    return _distance(point, nearest), nearest


def _gate_clearances(
    left_out: Sequence[tuple[str, tuple[float, float], float]], flown: Sequence[tuple[str, tuple[float, float]]]
) -> dict[str, float]:
    """The distance from the middle of every gate in `left_out` (name, middle, radius) that the flight keeps: the radius
    and `POKER_CLEARANCE_M` to spare. A gate that lies within the radius of the middle of a gate that is flown through
    cannot be left out. Where a gate that is flown through (its middle is fixed) leaves less room than the spare beyond
    the radius, the spare is half of that room."""
    clearances = {}
    for name, centre, radius in left_out:
        spare = POKER_CLEARANCE_M
        for other, middle in flown:
            if _distance(centre, middle) <= radius:
                raise SyntheticFlightError(
                    f"{name} cannot be skipped: it is {_distance(centre, middle):.0f} m from {other}, which is flown "
                    f"through, and a card is given within {radius:.0f} m of the middle of a gate."
                )
            room = _distance(centre, middle) - radius
            if room < POKER_CLEARANCE_M:
                spare = min(spare, room / 2.0)
        clearances[name] = radius + spare
    return clearances


def _clear_of_gates(
    points: list[tuple[float, float]],
    left_out: Sequence[tuple[str, tuple[float, float], float]],
    flown: Sequence[tuple[str, tuple[float, float]]],
) -> list[tuple[float, float]]:
    """`points` (the path, straight between them) with detours round the gates in `left_out` (name, middle, radius) that
    it passes within the radius of, with the spare of `_gate_clearances`. The first and the last point are not moved."""
    clearances = _gate_clearances(left_out, flown)
    result = list(points)
    for _ in range(4 * len(left_out) + 4):
        for name, centre, radius in left_out:
            clearance = clearances[name]
            for index in range(len(result) - 1):
                distance, nearest = _nearest_on_segment(centre, result[index], result[index + 1])
                if distance >= clearance:
                    continue
                if distance > 1e-6:
                    away = _unit_vector(centre, nearest)
                else:  # straight through the middle: round it to the left
                    heading = _unit_vector(result[index], result[index + 1])
                    away = (-heading[1], heading[0])
                result.insert(index + 1, _moved(centre, away, 1.5 * clearance))
                break
            else:
                continue
            break  # the path changed: look at every gate again
        else:
            return result
    raise SyntheticFlightError(
        "The flight cannot be made round the gates that are skipped without passing within the radius of one of them."
    )


def _room_of(points, keep) -> float:
    """How far the straight path through `points` is clear of the gates in `keep` (middle, distance to keep away): the
    smallest distance beyond the distance to keep (negative: it passes within it)."""
    return min(
        (
            min(_nearest_on_segment(centre, a, b)[0] for a, b in zip(points, points[1:])) - distance
            for centre, distance in keep
        ),
        default=0.0,
    )


def _single_gate_path(
    gate: tuple[float, float], left_out: Sequence[tuple[tuple[float, float], float]]
) -> list[tuple[float, float]]:
    """The lead-in, the gate and the lead-out of a poker flight through one gate. The path is east-west unless that
    passes a gate that is left out within its radius (and the spare): the lead-in and lead-out cannot be moved by the
    detours, so the direction is chosen so that they clear it, the middle of the gate being fixed. The eight directions
    that are tried first (east-west, north-south, then the diagonals) keep the flights that have always been made; if
    none clears, every half degree is tried and the one that clears the most is used."""
    keep = [(centre, radius + POKER_CLEARANCE_M) for centre, radius in left_out]
    best, best_room = None, -math.inf
    candidates = (0, 90, 45, 135, 22.5, 67.5, 112.5, 157.5, *(index * 0.5 for index in range(360)))
    for degrees in candidates:
        heading = (math.cos(math.radians(degrees)), math.sin(math.radians(degrees)))
        points = [_moved(gate, heading, -1500.0), gate, _moved(gate, heading, 1500.0)]
        room = _room_of(points, keep)
        if room >= 0:
            return points
        if room > best_room:
            best, best_room = points, room
    return best


LEAD_IN_M = 1000.0


def _lead_in(first, towards, keep) -> tuple[float, float]:
    """The point `LEAD_IN_M` before the first gate that is flown through (`first`; the line to the next, `towards`), on
    the line of the first leg unless that is within the distance to keep (`keep`: middle, distance) of a gate that is
    left out: the detours cannot move it, so the direction is the one nearest to that line that clears them all, the
    gate itself not being moved. When none does, the line of the first leg (the detours then say so)."""
    straight = _unit_vector(towards, first)
    if all(_distance(_moved(first, straight, LEAD_IN_M), centre) >= distance for centre, distance in keep):
        return _moved(first, straight, LEAD_IN_M)
    # The headings that end within `distance` of a gate are an interval round its bearing: law of cosines
    blocked = []
    for centre, distance in keep:
        separation = _distance(first, centre)
        cosine = (LEAD_IN_M**2 + separation**2 - distance**2) / (2.0 * LEAD_IN_M * separation)
        if cosine < 1.0:
            blocked.append(
                (
                    math.degrees(math.atan2(centre[1] - first[1], centre[0] - first[0])),
                    math.degrees(math.acos(max(-1.0, cosine))),
                )
            )
    base = math.degrees(math.atan2(straight[1], straight[0]))
    best = None
    for index in range(720):
        degrees = index * 0.5
        if any(abs((degrees - centre + 180.0) % 360.0 - 180.0) <= half + 0.5 for centre, half in blocked):
            continue
        offset = abs((degrees - base + 180.0) % 360.0 - 180.0)
        if best is None or offset < best[0]:
            best = (offset, degrees)
    if best is None:
        return _moved(first, straight, LEAD_IN_M)
    heading = (math.cos(math.radians(best[1])), math.sin(math.radians(best[1])))
    return _moved(first, heading, LEAD_IN_M)


def _poker(contestant, context: _Context) -> SyntheticFlight:
    """Fly through the middle of every gate of the route, in route order: the poker run gives a card for each gate the
    aircraft gets within the gate's radius of, once, whatever the order and the time."""
    _refuse_deviations(context, "the poker run")
    gates = [
        waypoint
        for waypoint in contestant.navigation_task.route.waypoints
        if waypoint.type != "dummy" and not getattr(waypoint, "on_curved_segment", False)
    ]
    if not gates:
        raise SyntheticFlightError("The route has no gates to collect cards at.")
    skipped = list(dict.fromkeys(context.options.skip_gates))
    unknown = [name for name in skipped if name not in [gate.name for gate in gates]]
    if unknown:
        raise SyntheticFlightError(
            f"{', '.join(map(repr, unknown))} is not a gate of this flight. "
            f"The gates that can be used are: {', '.join(gate.name for gate in gates)}."
        )
    # The skipped gates are left out of the flight, which goes straight on to the next one
    left_out = [gate for gate in gates if gate.name in skipped]
    gates = [gate for gate in gates if gate.name not in skipped]
    if not gates:
        raise SyntheticFlightError("At least one gate must be flown through.")
    points = [_xy(context.projector, gate.latitude, gate.longitude) for gate in gates]
    middle_of = {gate.name: _xy(context.projector, gate.latitude, gate.longitude) for gate in [*gates, *left_out]}
    if len(points) == 1:
        points = _single_gate_path(
            points[0], [(middle_of[gate.name], _gate_radius(gate, context.projector)) for gate in left_out]
        )
    else:
        clearances = _gate_clearances(
            [(gate.name, middle_of[gate.name], _gate_radius(gate, context.projector)) for gate in left_out],
            [(gate.name, middle_of[gate.name]) for gate in gates],
        )
        keep = [(middle_of[gate.name], clearances[gate.name]) for gate in left_out]
        points = [_lead_in(points[0], points[1], keep), *points]
    # A card is given for every gate the aircraft gets within the gate's radius of, so the straight flight between the
    # gates that remain must stay clear of the ones that are left out
    points = _clear_of_gates(
        points,
        [(gate.name, middle_of[gate.name], _gate_radius(gate, context.projector)) for gate in left_out],
        [(gate.name, middle_of[gate.name]) for gate in gates],
    )
    reference = points.index(middle_of[gates[0].name])  # the first gate (detours may come before it)
    cumulative = [0.0]
    for a, b in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + _distance(a, b))
    knots = [
        Knot(point[0], point[1], (length - cumulative[reference]) / context.speed_ms)
        for point, length in zip(points, cumulative)
    ]
    track = sample_plan(Plan(knots, context.projector, context.start_time), context.options.altitude)
    choices = {"gates": [gate.name for gate in gates], "gates_to_collect": len(gates)}
    if skipped:
        choices["gates_skipped"] = skipped
    return SyntheticFlight(track, context.definition.key, context.seed, choices)


# ---------------------------------------------------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------------------------------------------------


def _landing(contestant, context: _Context) -> SyntheticFlight:
    """Fly the approach to the landing gate and cross it, `rounds` times (a rectangular pattern between), landing after
    the last. The landing task counts every crossing of the landing gate that is more than 30 s after the one before."""
    _refuse_deviations(context, "the landing task")
    route = contestant.navigation_task.route
    gates = [waypoint for waypoint in route.waypoints if waypoint.type == "ldg"] or list(route.landing_gates)
    if not gates:
        raise SyntheticFlightError("The route has no landing gate.")
    rounds = max(1, int(context.options.rounds))
    if rounds > MAXIMUM_LANDING_ROUNDS:
        raise SyntheticFlightError(
            f"A landing flight can have at most {MAXIMUM_LANDING_ROUNDS} approaches, {rounds} were asked for."
        )
    centre, normal = _gate_frame(gates[0], context.projector)
    along = (-normal[1], normal[0])
    approach = _moved(centre, normal, -APPROACH_M)
    beyond = _moved(centre, normal, PATTERN_LENGTH_AFTER_M)
    side = PATTERN_WIDTH_M
    points = [approach, centre]
    crossing_indices = [1]
    for _ in range(rounds - 1):
        points.extend([beyond, _moved(beyond, along, side), _moved(approach, along, side), approach, centre])
        crossing_indices.append(len(points) - 1)
    points.append(_moved(centre, normal, ROLL_OUT_M))
    cumulative = [0.0]
    for a, b in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + _distance(a, b))
    speed = context.speed_ms
    knots = [Knot(point[0], point[1], length / speed) for point, length in zip(points, cumulative)]
    knots.append(Knot(points[-1][0], points[-1][1], knots[-1].t + 90.0))
    gate_time = contestant.gate_times.get(gates[0].name) or context.start_time
    # The first crossing is at the gate's time: the plan's time zero is the first knot.
    reference = gate_time - datetime.timedelta(seconds=knots[crossing_indices[0]].t)
    track = sample_plan(Plan(knots, context.projector, reference), context.options.altitude)
    choices = {"landing_gate": gates[0].name, "rounds": rounds, "expected_crossings": rounds}
    return SyntheticFlight(track, context.definition.key, context.seed, choices)


# ---------------------------------------------------------------------------------------------------------------------
# The registry dispatch
# ---------------------------------------------------------------------------------------------------------------------

Generator = Callable[[object, _Context], SyntheticFlight]

# One entry per task type key of display.utilities.task_types.TASK_TYPE_REGISTRY, and "" for a task that has none.
# test_synthetic_flight_registry fails when a task type has no entry.
GENERATORS: dict[str, Generator] = {
    LEGACY_PRECISION: _gate_timed,
    LEGACY_ANR_CORRIDOR: _gate_timed,
    LEGACY_AIRSPORTS: _gate_timed,
    LEGACY_AIRSPORT_CHALLENGE: _gate_timed,
    LEGACY_POKER: _poker,
    LEGACY_LANDING: _landing,
    CURVE_NAVIGATION_TIME_ESTIMATION: _gate_timed,
    PRECISION_NAVIGATION: _gate_timed,
    CONTRACT_NAVIGATION_TIME_CONTROLS: _contract,
    KNOWN_CIRCUIT: _gate_timed,
    UNKNOWN_LEGS: _gate_timed,
    TURNPOINT_HUNT: _hunt,
    CIRCLE: _circle,
    ANR_CATALOGUE: _gate_timed,
    LIMITED_FUEL_TURNPOINT_HUNT: _hunt,
    DURATION: _duration,
    UNSPECIFIED_TASK_TYPE.key: _gate_timed,
}


def generator_for(definition: TaskTypeDefinition) -> Generator:
    try:
        return GENERATORS[definition.key]
    except KeyError:
        raise SyntheticFlightError(
            f"No synthetic flight is defined for the task type {definition.key!r}. Add it to GENERATORS in "
            "display/services/synthetic_flight_choices.py."
        ) from None


def task_type_definition(contestant) -> TaskTypeDefinition:
    """The registry entry of the contestant's task: its subtype, or its family's default, or Unspecified."""
    return find_task_type_for(contestant.navigation_task) or UNSPECIFIED_TASK_TYPE


def synthetic_flight_for(
    contestant,
    *,
    seed: Optional[int] = None,
    deviations: Sequence[Deviation] = (),
    redeclare: bool = False,
    radius_m: Optional[float] = None,
    direction: str = "left",
    airborne_minutes: Optional[float] = None,
    altitude: float = DEFAULT_ALTITUDE_M,
    rounds: int = 1,
    include_points: Sequence[str] = (),
    radius_range_m: Optional[tuple[float, float]] = None,
    centre_shift_m: float = 0.0,
    landing_outside_area: bool = False,
    skip_gates: Sequence[str] = (),
) -> SyntheticFlight:
    """A flight that the contestant's task should score as a perfect one (with `deviations` applied), and what was chosen.

    The call is atomic with respect to the declaration: when it raises, nothing it saved is kept.

    For a task with a declaration that the contestant has not made (2.A3, 2.A6, 2.B2, and 2.A1 and 2.A2 which are not
    scored without one) a declaration is chosen and saved, as the declaration page would save it; an existing
    declaration is flown and left alone unless `redeclare` is true. A `seed` makes the random choices repeatable (the
    seed used is in the result). `radius_m` and `direction` are for the circle, `airborne_minutes` for the duration
    task and `rounds` for the landing task; `deviations` cannot be combined with those.

    Errors that are not deviations of a gate time or position: `include_points` (contract, hunts) makes the chosen
    declaration contain those catalogue points, `radius_range_m` (Rmin, Rmax) and `centre_shift_m` fly the circle with a
    radius that varies and around a point beside the centre, `landing_outside_area` comes to rest outside the landing
    area of the duration task, `skip_gates` leaves gates of the poker run out of the flight.
    """
    actual_seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
    options = FlightOptions(
        seed=actual_seed,
        deviations=tuple(deviations),
        redeclare=redeclare,
        radius_m=radius_m,
        direction=direction,
        airborne_minutes=airborne_minutes,
        altitude=altitude,
        rounds=rounds,
        include_points=tuple(include_points),
        radius_range_m=radius_range_m,
        centre_shift_m=centre_shift_m,
        landing_outside_area=landing_outside_area,
        skip_gates=tuple(skip_gates),
    )
    definition = task_type_definition(contestant)
    generator = generator_for(definition)
    contestant = _fresh(contestant)
    context = _Context(
        contestant=contestant,
        definition=definition,
        options=options,
        rng=random.Random(actual_seed),
        seed=actual_seed,
        projector=contestant.navigation_task.get_projector(),
    )
    # A declaration the generator saves is only kept when the flight is made: a failure after it (an unknown gate in a
    # deviation, a route the flight does not fit) leaves the contestant's declaration and compiled task as they were.
    try:
        with transaction.atomic():
            flight = generator(contestant, context)
    except FlightTooLongError as error:
        raise SyntheticFlightError(str(error)) from error
    flight.notes.extend(context.notes)
    return flight


# ---------------------------------------------------------------------------------------------------------------------
# GPX and scoring
# ---------------------------------------------------------------------------------------------------------------------


def positions_to_gpx(positions: Sequence[SimPosition], name: str = "Synthetic flight") -> str:
    """The positions as a GPX track with the time and the elevation (metres) of every point. The upload of a GPX track
    for a contestant (display.tasks.import_gpx_track) reads exactly this: points with a time zone aware time."""
    gpx = gpxpy.gpx.GPX()
    gpx.creator = "airsports live tracking synthetic flight"
    track = gpxpy.gpx.GPXTrack(name=name)
    gpx.tracks.append(track)
    segment = gpxpy.gpx.GPXTrackSegment()
    track.segments.append(segment)
    for position in positions:
        segment.points.append(
            gpxpy.gpx.GPXTrackPoint(
                position.latitude, position.longitude, elevation=position.altitude, time=position.time
            )
        )
    return gpx.to_xml()


def contestant_has_track(contestant) -> bool:
    from display.models import ContestantUploadedTrack

    return (
        contestant.contestantreceivedposition_set.exists()
        or contestant.scorelogentry_set.exists()
        or ContestantUploadedTrack.objects.filter(contestant=contestant).exists()
    )


def score_flight(contestant, positions: Sequence[SimPosition]) -> dict:
    """Score `positions` for the contestant through the code of an uploaded GPX file, in this process.

    The upload (ContestantViewSet.gpx_track) refuses while the calculator is running, validates the file, resets the
    contestant's track and score and queues display.tasks.import_gpx_track on Celery; that task is a thin wrapper of
    playback_tools.playback.insert_gpx_file, which is called here directly (so no Celery worker, and no old worker
    code, is involved). It replaces the contestant's existing track and score. Returns the contestant's score afterwards.
    """
    from display.models import ContestantTrack
    from display.utilities.calculator_running_utilities import is_calculator_running
    from playback_tools.playback import GpxImportError, insert_gpx_file, validate_gpx_file

    contestant = _fresh(contestant)
    if is_calculator_running(contestant.pk):
        raise SyntheticFlightError("The calculator is running for this contestant: terminate it or wait for it to end.")
    if not positions:
        # Before the reset: the import of a track without points fails after it has deleted the existing one
        raise SyntheticFlightError("The flight has no positions to score.")
    gpx = positions_to_gpx(positions)
    validate_gpx_file(gpx)
    # Everything insert_gpx_file checks before it starts processing is checked here, before the reset: that the file
    # can be read (with the parser it uses) and has a position with a time. A failure after the reset can then only be
    # in the processing (the scoring, Redis or Traccar), and the old track is not restored then: the upload of a GPX
    # file does the same (it resets, then imports on Celery, and a failed import leaves the contestant without a track).
    try:
        parsed = gpxpy.parse(gpx.encode("utf-8"))
    except Exception as error:
        raise SyntheticFlightError(
            f"The flight could not be scored: the GPX file could not be read ({error})."
        ) from error
    if not any(point.time for track in parsed.tracks for segment in track.segments for point in segment.points):
        raise SyntheticFlightError("The flight could not be scored: the GPX file has no position with a time.")
    contestant.reset_track_and_score()
    try:
        insert_gpx_file(contestant, gpx.encode("utf-8"))
    except GpxImportError as error:
        raise SyntheticFlightError(f"The flight could not be scored: {error}.") from error
    track = ContestantTrack.objects.get(contestant=contestant)
    return {"score": track.score, "calculator_finished": track.calculator_finished}
