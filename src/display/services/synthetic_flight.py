"""Synthetic flight generation: the track of a flight over a route, as positions at a fixed rate.

`generate_track` turns the contestant's effective waypoints and gate times into 1 Hz positions that follow the legs and
cross every gate at its expected time, with a lead-in before the first gate and a lead-out after the last one. Small,
composable `Deviation` objects (time offset, missed gate, skipped gate, orbit, reversal, double crossing, ...) change the
flight; `circle_flight` builds the 2.A7 circle manoeuvre and `duration_flight` the 2.B3 flight. The scoring tests
(display/calculators/tests/flight_simulator.py) and the synthetic_flight management command both build on this.

Geometry is done in a local metric frame (east x, north y) from a `Projector`; positive lateral offsets are to the
right of the direction of flight. Samples are taken half a second off the whole-second grid by default so that no
sample lies exactly on a gate line (gate times are whole seconds), which would make the crossing ambiguous.
"""

import bisect
import datetime
import math
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Optional, Sequence

from display.models.contestant_utility_models import ContestantReceivedPosition
from display.utilities.coordinate_utilities import Projector

KNOT_IN_MS = 1852.0 / 3600.0
NAUTICAL_MILE_IN_M = 1852.0
UTC = datetime.timezone.utc


# ---------------------------------------------------------------------------------------------------------------------
# Small geometry helpers (metric frame: x east, y north)
# ---------------------------------------------------------------------------------------------------------------------


def _unit(dx: float, dy: float) -> tuple[float, float]:
    length = math.hypot(dx, dy)
    if length == 0:
        raise ValueError("Zero-length direction")
    return dx / length, dy / length


def _right(direction: tuple[float, float]) -> tuple[float, float]:
    """The unit vector to the right of a direction of flight."""
    return direction[1], -direction[0]


def _bearing_deg(dx: float, dy: float) -> float:
    return math.degrees(math.atan2(dx, dy)) % 360.0


def _signed_bearing_change(first: float, second: float) -> float:
    return (second - first + 540.0) % 360.0 - 180.0


def _xy_to_lat_lon(projector: Projector, x: float, y: float) -> tuple[float, float]:
    lon, lat = projector.from_projection.transform(x, y)
    return lat, lon


# ---------------------------------------------------------------------------------------------------------------------
# Positions and altitude
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SimPosition:
    """One generated position report. Speed is in knots, course in degrees true."""

    latitude: float
    longitude: float
    time: datetime.datetime
    altitude: float
    speed: float
    course: float

    def to_received_position(self, contestant=None) -> ContestantReceivedPosition:
        """An unsaved ContestantReceivedPosition, as the position processor hands to the orchestrator.

        projected_x/projected_y stay None: the orchestrator projects them itself when it has a projector.
        """
        return ContestantReceivedPosition(
            contestant=contestant,
            time=self.time,
            latitude=self.latitude,
            longitude=self.longitude,
            altitude=self.altitude,
            speed=self.speed,
            course=self.course,
        )


@dataclass(frozen=True)
class AltitudeSegment:
    """Fly at `altitude` from `start` until `end` (forever when end is None, i.e. a step)."""

    start: datetime.datetime
    end: Optional[datetime.datetime]
    altitude: float


@dataclass(frozen=True)
class AltitudeProfile:
    """Altitude as a function of time: a base altitude with optional steps and excursions (later ones win)."""

    base: float = 1000.0
    segments: tuple[AltitudeSegment, ...] = ()

    def at(self, time: datetime.datetime) -> float:
        altitude = self.base
        for segment in self.segments:
            if time >= segment.start and (segment.end is None or time < segment.end):
                altitude = segment.altitude
        return altitude


def _altitude_function(altitude) -> Callable[[datetime.datetime], float]:
    if isinstance(altitude, AltitudeProfile):
        return altitude.at
    if callable(altitude):
        return altitude
    return lambda _time: float(altitude)


# ---------------------------------------------------------------------------------------------------------------------
# The plan: timed knots joined by straight segments
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class Knot:
    """A point the aircraft passes at time `t` (seconds from the plan's reference time). Named knots are gates."""

    x: float
    y: float
    t: float
    name: Optional[str] = None
    width_m: float = 0.0
    # Set on the point flown straight on past the named gate `overfly_of` (see build_plan's `overfly_turns_deg`).
    overfly_of: Optional[str] = None
    # Whether the knot carries a time of its own (a gate with an expected time, the lead-in and the lead-out) or was timed
    # by distance between such knots (curve points, gates without a time, the point flown on past a sharp turn). Knots
    # made by hand are timed.
    timed: bool = True
    # The time the plan gave the knot before any deviation moved it (None for knots made later or by hand)
    scheduled_t: Optional[float] = None


class Plan:
    """The flight as an ordered list of knots, flown at constant speed along straight segments between them."""

    def __init__(
        self,
        knots: list[Knot],
        projector: Projector,
        reference_time: datetime.datetime,
        overfly_turns_deg: Optional[float] = None,
        overfly_s: float = 0.0,
    ):
        self.knots = knots
        self.projector = projector
        self.reference_time = reference_time
        # How the points flown on past sharp turns were made (None: there are none), so that a deviation that changes
        # the legs can make them again (see build_plan)
        self.overfly_turns_deg = overfly_turns_deg
        self.overfly_s = overfly_s

    # -- lookups --------------------------------------------------------------------------------------------------

    def index_of(self, name: str) -> int:
        for index, knot in enumerate(self.knots):
            if knot.name == name:
                return index
        raise ValueError(f"Gate {name!r} is not in the plan")

    def next_named(self, index: int) -> int:
        for candidate in range(index + 1, len(self.knots)):
            if self.knots[candidate].name is not None:
                return candidate
        return len(self.knots) - 1

    def overfly_knots(self, name: str) -> list[Knot]:
        """The points that carry the aircraft straight on past the named gate before a sharp turn (usually none)."""
        return [knot for knot in self.knots if knot.overfly_of == name]

    def segment_direction(self, index: int) -> tuple[float, float]:
        """Unit direction of the segment starting at knot `index`."""
        start, end = self.knots[index], self.knots[index + 1]
        return _unit(end.x - start.x, end.y - start.y)

    def segment_speed(self, index: int) -> float:
        """Speed in m/s along the segment starting at knot `index`."""
        start, end = self.knots[index], self.knots[index + 1]
        return math.hypot(end.x - start.x, end.y - start.y) / (end.t - start.t)

    def tangent(self, index: int) -> tuple[float, float]:
        """Unit direction of flight through a knot: the bisector of the incoming and outgoing segments."""
        directions = []
        if index > 0:
            directions.append(self.segment_direction(index - 1))
        if index < len(self.knots) - 1:
            directions.append(self.segment_direction(index))
        return _unit(sum(d[0] for d in directions), sum(d[1] for d in directions))

    # -- editing --------------------------------------------------------------------------------------------------

    def insert_knot_at(self, t: float) -> int:
        """Make sure there is a knot at time `t` (interpolated on the segment containing it) and return its index."""
        times = [knot.t for knot in self.knots]
        if not times[0] <= t <= times[-1]:
            raise ValueError(f"Time {t} is outside the flight")
        index = min(bisect.bisect_right(times, t) - 1, len(self.knots) - 2)
        if abs(self.knots[index].t - t) < 1e-9:
            return index
        if abs(self.knots[index + 1].t - t) < 1e-9:
            return index + 1
        start, end = self.knots[index], self.knots[index + 1]
        fraction = (t - start.t) / (end.t - start.t)
        self.knots.insert(
            index + 1, Knot(start.x + fraction * (end.x - start.x), start.y + fraction * (end.y - start.y), t)
        )
        return index + 1

    def insert_path(
        self,
        after_index: int,
        points: Sequence[tuple[float, float]],
        t_start: float,
        t_end: float,
        to: Optional[tuple[float, float]] = None,
    ):
        """Insert `points` after knot `after_index`, timed by distance travelled from `t_start` to `t_end`.

        The path runs from the knot at `after_index` through `points`. Without `to` the last point is reached at
        `t_end`; with `to` (a point that already is a knot, reached at `t_end`) the path continues on to it.
        """
        origin = self.knots[after_index]
        chain = [(origin.x, origin.y), *points, *([to] if to else [])]
        lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(chain, chain[1:])]
        total = sum(lengths)
        if total == 0:
            raise ValueError("Path has no length")
        travelled = 0.0
        new_knots = []
        for point, length in zip(points, lengths):
            travelled += length
            new_knots.append(Knot(point[0], point[1], t_start + (t_end - t_start) * travelled / total))
        self.knots[after_index + 1 : after_index + 1] = new_knots

    def validate(self):
        """Times must strictly increase: a deviation that does not fit between its neighbours is a ValueError."""
        for first, second in zip(self.knots, self.knots[1:]):
            if second.t <= first.t:
                raise ValueError(
                    f"Deviations do not fit: {first.name or 'point'} at {first.t:.1f}s is followed by "
                    f"{second.name or 'point'} at {second.t:.1f}s"
                )


# ---------------------------------------------------------------------------------------------------------------------
# Deviations
# ---------------------------------------------------------------------------------------------------------------------


class DeviationError(ValueError):
    """A deviation that cannot be made, in words for the person who chose it (not a fault of the generator)."""


class FlightTooLongError(DeviationError):
    """A flight with more positions than can be generated, in words for the person who asked for it."""


# The most positions a generated flight may have: a flight lasts at most as long as a contestant is tracked (five hours),
# and this is more than that at one position a second. A larger one is a mistake (minutes for seconds) that would
# otherwise fill the memory of the process that makes it.
MAXIMUM_POSITIONS = 25000


class Deviation:
    """A change to the flight plan. Deviations are applied in `phase` order (stable within a phase)."""

    phase = 50

    def order_in_phase(self, plan: Plan) -> int:
        """Where the deviation goes among those of its phase: the lower first (equal ones in the order given)."""
        return 0

    def apply(self, plan: Plan):  # pragma: no cover - interface
        raise NotImplementedError


def apply_deviations(plan: Plan, deviations: Iterable[Deviation]):
    """Apply `deviations` to the plan: by phase, and within a phase by `order_in_phase` (stable), so that the flight does
    not depend on the order in which the deviations were given. The time offsets of the flight are applied together
    (`apply_time_offsets`), at the place of the first of them."""
    deviations = list(deviations)
    offsets_done = False
    for deviation in sorted(deviations, key=lambda item: (item.phase, item.order_in_phase(plan))):
        if isinstance(deviation, TimeOffset):
            if not offsets_done:
                offsets_done = True
                apply_time_offsets(plan, [item for item in deviations if isinstance(item, TimeOffset)])
            continue
        deviation.apply(plan)


@dataclass
class VisitOrder(Deviation):
    """Visit the named gates in `order` instead of the route order. The gates keep their time slots in sequence."""

    order: Sequence[str]
    phase = 10

    def apply(self, plan: Plan):
        indices = [plan.index_of(name) for name in self.order]
        # The points flown on past the sharp turns belong to the old legs: they are made again from the new ones
        remade = plan.overfly_turns_deg is not None
        if remade:
            names = list(self.order)
            plan.knots[:] = [knot for knot in plan.knots if knot.overfly_of is None]
            indices = [plan.index_of(name) for name in names]
        indices.sort()
        slots = [plan.knots[index].t for index in indices]
        sources = {name: plan.knots[plan.index_of(name)] for name in self.order}
        for index, slot, name in zip(indices, slots, self.order):
            # The gate is now timed from the slot it took: a later offset of it is an offset from there
            plan.knots[index] = replace(sources[name], t=slot, scheduled_t=slot)
        plan.validate()
        if remade:
            # As build_plan made them: between the first and the last gate, not at the lead-in and the lead-out
            plan.knots[1:-1] = _with_overflights(plan.knots[1:-1], plan.overfly_turns_deg, plan.overfly_s)


@dataclass
class SkipGate(Deviation):
    """Fly directly from the previous gate to the next, never visiting `gate`."""

    gate: str
    phase = 20

    def apply(self, plan: Plan):
        overflown = plan.overfly_knots(self.gate)
        del plan.knots[plan.index_of(self.gate)]
        plan.knots[:] = [knot for knot in plan.knots if all(knot is not other for other in overflown)]
        plan.validate()


@dataclass
class LateralOffset(Deviation):
    """Pass `gate` `metres` to the right of the gate centre (negative: to the left)."""

    gate: str
    metres: float
    phase = 30

    def apply(self, plan: Plan):
        if not math.isfinite(self.metres):
            raise DeviationError(f"{self.gate} cannot be flown {self.metres} m to the right: not a number of metres.")
        index = plan.index_of(self.gate)
        normal = _right(plan.tangent(index))
        for knot in [plan.knots[index], *plan.overfly_knots(self.gate)]:
            knot.x += normal[0] * self.metres
            knot.y += normal[1] * self.metres


@dataclass
class MissGate(Deviation):
    """Pass `gate` outside the end of its gate line, `margin_m` beyond half the gate width."""

    gate: str
    margin_m: float = 150.0
    side: str = "right"
    phase = 30

    def apply(self, plan: Plan):
        index = plan.index_of(self.gate)
        distance = plan.knots[index].width_m / 2.0 + self.margin_m
        LateralOffset(self.gate, distance if self.side == "right" else -distance).apply(plan)


def _seconds_text(seconds: float) -> str:
    return f"{seconds:.0f}" if abs(seconds - round(seconds)) < 0.05 else f"{seconds:.1f}"


@dataclass
class TimeOffset(Deviation):
    """Cross `gate` `seconds` late (negative: early). Only that gate moves; the legs on each side are stretched.

    A leg runs from one timed gate to the next, and the points on it that have no time of their own (curve points,
    gates without an expected time, the point flown on past a sharp turn) keep their place on it: they are re-timed in
    proportion, so they stay in order and the leg is flown at an even speed. The points flown on past the gate itself
    move with it. A gate that has no time of its own (a hidden gate) just moves, without re-timing its neighbours.
    The lead-in and the lead-out count as timed: a late start point is reached from the same lead-in, which then takes
    longer.

    Applied after the deviations that remove or move gates (visit order, skip) and before those that add points.

    The offsets of a flight are applied together, whatever the order they were given in (`apply_time_offsets`): an
    offset of a point without a time is always from the time the plan gave it (its scheduled time), and it keeps that
    time whatever the timed gates around it do. (A point at 50 s on a leg from 0 s to 100 s that is made 10 s late is at
    60 s, with or without the gate at 100 s made 20 s late, which would otherwise stretch the leg and take it to 72 s.)
    `apply_deviations` applies them together; `apply` alone is the offset of this one.
    """

    gate: str
    seconds: float
    phase = 40

    def order_in_phase(self, plan: Plan) -> int:
        try:
            return 0 if plan.knots[plan.index_of(self.gate)].timed else 1
        except ValueError:  # not in the plan: apply says so
            return 0

    def apply(self, plan: Plan):
        apply_time_offsets(plan, [self])


def apply_time_offsets(plan: Plan, offsets: Sequence["TimeOffset"]):
    """Apply all the time offsets of a flight together, so that the flight does not depend on their order.

    The final time of every timed gate is its time plus the offsets asked for it, and that schedule is validated once
    (the times must increase: a gate that does not fit is a DeviationError that names it and the largest offset that
    does). The points without a time of their own are then placed from the ORIGINAL schedule: those between two timed
    gates keep their place on the stretch between them (re-timed in proportion), the point flown on past a sharp turn
    keeps its delay after its gate (shortened only when the next timed gate comes closer than that), and the offsets of
    points without a time of their own are from the time the plan gave them, whatever the timed gates around them do.
    """
    for offset in offsets:
        if not math.isfinite(offset.seconds):
            raise DeviationError(f"{offset.gate} cannot be {offset.seconds} s late: that is not a number of seconds.")
    knots = plan.knots
    original = [knot.t for knot in knots]
    timed_shift: dict[int, float] = {}
    untimed_shift: dict[int, float] = {}
    for offset in offsets:
        index = plan.index_of(offset.gate)
        target = timed_shift if knots[index].timed else untimed_shift
        target[index] = target.get(index, 0.0) + offset.seconds
    anchors = [i for i, knot in enumerate(knots) if knot.timed and knot.overfly_of is None]
    final = {i: original[i] + timed_shift.get(i, 0.0) for i in anchors}
    flown_on = {
        i: [j for j, other in enumerate(knots) if knots[i].name is not None and other.overfly_of == knots[i].name]
        for i in anchors
    }
    end_of = {i: max(flown_on[i], default=i) for i in anchors}
    pairs = list(zip(anchors, anchors[1:]))
    for first, second in pairs:
        shift_first, shift_second = timed_shift.get(first, 0.0), timed_shift.get(second, 0.0)
        # The final times of the gates must increase, whichever of the two moved; the point flown on past the first is
        # then shortened to fit between them (it keeps its full delay when that fits)
        if shift_first > 0 and final[second] <= final[first]:
            room = final[second] - original[first]
            raise DeviationError(
                f"{knots[first].name} cannot be {_seconds_text(shift_first)} s late: the next timed point, "
                f"{knots[second].name or 'the lead-out'}, is only {_seconds_text(room)} s after it. "
                f"Choose less than {_seconds_text(room)} s."
            )
        if shift_second < 0 and final[second] <= final[first]:
            room = original[second] - final[first]
            raise DeviationError(
                f"{knots[second].name} cannot be {_seconds_text(-shift_second)} s early: the previous timed point, "
                f"{knots[first].name or 'the lead-in'}, is only {_seconds_text(room)} s before it. "
                f"Choose less than {_seconds_text(room)} s."
            )
    for first, second in pairs:
        start, end = original[first], original[end_of[first]]
        delay = end - start
        delay_now = delay
        if delay > 0 and final[first] + delay >= final[second]:
            delay_now = 0.5 * (final[second] - final[first])
        end_now = final[first] + delay_now
        scale = (final[second] - end_now) / (original[second] - end)
        for i in range(first + 1, second):
            if i in flown_on[first]:
                knots[i].t = final[first] + (original[i] - start) * (delay_now / delay)
            else:
                knots[i].t = end_now + (original[i] - end) * scale
    for i in anchors:
        knots[i].t = final[i]
    for index, seconds in untimed_shift.items():
        # A point without a time of its own is late by `seconds` from the time the plan gave it, whatever the timed
        # gates around it did to its leg; what is flown on past it moves with it
        knot = knots[index]
        base = knot.scheduled_t if knot.scheduled_t is not None else knot.t
        shift = base + seconds - knot.t
        for moved in [knot, *plan.overfly_knots(knot.name)]:
            moved.t += shift
    plan.validate()


def _point_on_leg(plan: Plan, leg: str, fraction: float) -> tuple[int, float]:
    """Insert a knot at `fraction` (by time) of the leg that starts at gate `leg`; return its index and time."""
    start = plan.index_of(leg)
    end = plan.next_named(start)
    t = plan.knots[start].t + fraction * (plan.knots[end].t - plan.knots[start].t)
    return plan.insert_knot_at(t), t


@dataclass
class Orbit(Deviation):
    """A full 360 degree circle of `radius_m` flown at `fraction` of the leg that starts at gate `leg`."""

    leg: str
    fraction: float = 0.5
    radius_m: float = 500.0
    direction: str = "left"
    speed_kt: Optional[float] = None
    step_deg: float = 5.0

    def apply(self, plan: Plan):
        index, t = _point_on_leg(plan, self.leg, self.fraction)
        heading = plan.segment_direction(index)
        speed = self.speed_kt * KNOT_IN_MS if self.speed_kt else plan.segment_speed(index)
        sign = 1.0 if self.direction == "left" else -1.0
        normal = (-heading[1], heading[0]) if sign > 0 else _right(heading)
        origin = plan.knots[index]
        centre = (origin.x + normal[0] * self.radius_m, origin.y + normal[1] * self.radius_m)
        start_angle = math.atan2(origin.y - centre[1], origin.x - centre[0])
        steps = round(360.0 / self.step_deg)
        points = [
            (
                centre[0] + self.radius_m * math.cos(start_angle + sign * 2 * math.pi * k / steps),
                centre[1] + self.radius_m * math.sin(start_angle + sign * 2 * math.pi * k / steps),
            )
            for k in range(1, steps + 1)
        ]
        plan.insert_path(index, points, t, t + 2 * math.pi * self.radius_m / speed)
        plan.validate()


@dataclass
class Reverse(Deviation):
    """Fly backwards along the leg that starts at gate `leg` for `seconds`, then turn round and resume."""

    leg: str
    seconds: float
    fraction: float = 0.5

    def apply(self, plan: Plan):
        index, t = _point_on_leg(plan, self.leg, self.fraction)
        heading = plan.segment_direction(index)
        distance = plan.segment_speed(index) * self.seconds
        origin = plan.knots[index]
        back = (origin.x - heading[0] * distance, origin.y - heading[1] * distance)
        plan.insert_path(index, [back, (origin.x, origin.y)], t, t + 2 * self.seconds)
        plan.validate()


@dataclass
class ProcedureTurn(Deviation):
    """Fly a procedure turn at `gate`: carry on `overshoot_m` past it, turn the long way round and rejoin the route.

    The loop turns the opposite way to the route's own turn at the gate (a 160 degree right turn becomes a 200 degree
    left turn), with a circle of `radius_m`, and ends on the heading that points at the next gate. `direction` forces
    "left" or "right" instead (which makes it a wrong-way procedure turn). The path is flown at the leg's speed, so
    it has to fit before the next gate time.
    """

    gate: str
    radius_m: float = 300.0
    overshoot_m: float = 600.0
    direction: Optional[str] = None
    step_deg: float = 5.0

    def apply(self, plan: Plan):
        index = plan.index_of(self.gate)
        if index == 0 or index == len(plan.knots) - 1:
            raise ValueError("Gate needs a neighbour on each side")
        # The turn carries on past the gate by itself: the point that would be flown on past a sharp turn is not
        # needed, and the next gate is the next knot after it
        plan.knots[:] = [knot for knot in plan.knots if knot.overfly_of != self.gate]
        index = plan.index_of(self.gate)
        knot, following = plan.knots[index], plan.knots[index + 1]
        heading_in = plan.segment_direction(index - 1)
        route_turn = _signed_bearing_change(
            _bearing_deg(*heading_in), _bearing_deg(*plan.segment_direction(index))
        )  # positive: right
        if self.direction:
            sign = 1.0 if self.direction == "right" else -1.0
        else:
            sign = -1.0 if route_turn > 0 else 1.0
        start = (knot.x + heading_in[0] * self.overshoot_m, knot.y + heading_in[1] * self.overshoot_m)
        normal = _right(heading_in) if sign > 0 else (-_right(heading_in)[0], -_right(heading_in)[1])
        centre = (start[0] + normal[0] * self.radius_m, start[1] + normal[1] * self.radius_m)
        start_angle = math.atan2(start[1] - centre[1], start[0] - centre[0])

        def point_at(angle_deg: float) -> tuple[float, float]:
            angle = start_angle - sign * math.radians(angle_deg)
            return centre[0] + self.radius_m * math.cos(angle), centre[1] + self.radius_m * math.sin(angle)

        heading_start = _bearing_deg(heading_in[0], heading_in[1])

        def aims_at_next_gate(angle_deg: float) -> bool:
            """True once the turn has swept round at least as far as the bearing of the next gate from here."""
            point = point_at(angle_deg)
            target = _bearing_deg(following.x - point[0], following.y - point[1])
            return angle_deg >= (sign * (target - heading_start)) % 360.0

        finish = next((a for a in range(1, 721) if aims_at_next_gate(a)), None)
        if finish is None:
            raise ValueError("The procedure turn does not come round to the next gate")
        steps = int(finish // self.step_deg)
        points = [start, *(point_at(k * self.step_deg) for k in range(1, steps + 1))]
        if finish - steps * self.step_deg > 1e-6:
            points.append(point_at(finish))
        length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip([(knot.x, knot.y), *points], points))
        plan.insert_path(index, points, knot.t, knot.t + length / plan.segment_speed(index))
        plan.validate()


@dataclass
class DoubleCrossing(Deviation):
    """Cross `gate`, loop back round the end of its gate line and cross it again in the same direction.

    The second crossing is `gap_s` after the first. The loop stays `margin_m` beyond the gate line's end.
    """

    gate: str
    gap_s: float = 60.0
    distance_m: float = 300.0
    margin_m: float = 300.0

    def apply(self, plan: Plan):
        index = plan.index_of(self.gate)
        knot = plan.knots[index]
        forward = plan.tangent(index)  # with the point flown on past a sharp turn, the way in
        right = _right(forward)
        side = knot.width_m / 2.0 + self.margin_m
        d = self.distance_m
        # The loop leaves the gate itself: the point that would be flown on past a sharp turn comes after the second
        # crossing instead, in the same direction and at the same speed.
        overflown = plan.overfly_knots(self.gate)
        plan.knots[:] = [item for item in plan.knots if item.overfly_of != self.gate]

        def at(along: float, across: float):
            return knot.x + forward[0] * along + right[0] * across, knot.y + forward[1] * along + right[1] * across

        loop = [at(d, 0), at(d, side), at(-d, side), at(-d, 0), at(0, 0)]
        plan.insert_path(index, loop, knot.t, knot.t + self.gap_s)
        if overflown:
            second = index + len(loop)
            crossing, following = plan.knots[second], plan.knots[second + 1]
            seconds = overflown[0].t - knot.t
            seconds = min(seconds, 0.5 * (following.t - crossing.t))
            if seconds > 0:
                scale = seconds / (overflown[0].t - knot.t)
                plan.knots.insert(
                    second + 1,
                    replace(
                        overflown[0],
                        x=crossing.x + (overflown[0].x - knot.x) * scale,
                        y=crossing.y + (overflown[0].y - knot.y) * scale,
                        t=crossing.t + seconds,
                    ),
                )
        plan.validate()


@dataclass
class WrongDirectionCrossing(Deviation):
    """Cross `gate` exactly once, flying against the direction of the route.

    The aircraft goes round the end of the gate line to the far side, crosses the gate backwards, and goes round the
    end of the line again to carry on, so the gate line itself is crossed once, in the wrong direction.
    """

    gate: str
    distance_m: float = 300.0
    margin_m: float = 300.0

    def apply(self, plan: Plan):
        index = plan.index_of(self.gate)
        if index == 0 or index == len(plan.knots) - 1:
            raise ValueError("Gate needs a neighbour on each side")
        knot = plan.knots[index]
        forward = plan.tangent(index)  # with the point flown on past a sharp turn, the way in
        right = _right(forward)
        side = knot.width_m / 2.0 + self.margin_m
        d = self.distance_m
        # The path round the end of the line leads on to the next gate, not to the point flown on past a sharp turn
        plan.knots[:] = [item for item in plan.knots if item.overfly_of != self.gate]

        def at(along: float, across: float):
            return knot.x + forward[0] * along + right[0] * across, knot.y + forward[1] * along + right[1] * across

        before = [at(-d, side), at(d, side), at(d, 0)]
        after = [at(-d, 0), at(-d, side), at(d, side)]
        previous, following = plan.knots[index - 1], plan.knots[index + 1]
        # After first so the indices of the earlier insertion stay valid.
        plan.insert_path(index, after, knot.t, following.t, to=(following.x, following.y))
        plan.insert_path(index - 1, before, previous.t, knot.t, to=(knot.x, knot.y))
        plan.validate()


@dataclass
class SidewaysExcursion(Deviation):
    """Leave the straight leg line sideways by `distance_m` for `duration_s` and return, on the leg from `leg`.

    The aircraft keeps its progress along the leg; it moves out over `ramp_s`, holds, and moves back over `ramp_s`.
    """

    leg: str
    distance_m: float
    duration_s: float
    fraction: float = 0.5
    ramp_s: float = 10.0
    side: str = "right"

    def apply(self, plan: Plan):
        start_index = plan.index_of(self.leg)
        end_index = plan.next_named(start_index)
        t0 = plan.knots[start_index].t + self.fraction * (plan.knots[end_index].t - plan.knots[start_index].t)
        times = [t0, t0 + self.ramp_s, t0 + self.ramp_s + self.duration_s, t0 + 2 * self.ramp_s + self.duration_s]
        if times[-1] > plan.knots[end_index].t:
            raise ValueError("Excursion does not fit on the leg")
        if any(t0 < knot.t < times[-1] for knot in plan.knots):
            raise ValueError("Excursion overlaps another deviation")
        indices = [plan.insert_knot_at(t) for t in times]
        heading = plan.segment_direction(indices[0])
        normal = _right(heading) if self.side == "right" else (-_right(heading)[0], -_right(heading)[1])
        for index in indices[1:3]:
            plan.knots[index].x += normal[0] * self.distance_m
            plan.knots[index].y += normal[1] * self.distance_m
        plan.validate()


# ---------------------------------------------------------------------------------------------------------------------
# Track generation
# ---------------------------------------------------------------------------------------------------------------------


OVERFLY_SECONDS = 2.0


def _with_overflights(knots: list[Knot], threshold_deg: float, seconds: float) -> list[Knot]:
    """`knots` with a point straight on past every interior knot where the turn exceeds `threshold_deg`. Two seconds is
    about 70 m at 70 kt: more than one sample interval, so that a sample of the track lies beyond the gate line and the
    crossing is seen, and little enough not to reach the next gate line of a short leg."""
    result = [knots[0]]
    for index in range(1, len(knots) - 1):
        before, knot, after = knots[index - 1], knots[index], knots[index + 1]
        result.append(knot)
        incoming = _bearing_deg(knot.x - before.x, knot.y - before.y)
        outgoing = _bearing_deg(after.x - knot.x, after.y - knot.y)
        if abs(_signed_bearing_change(incoming, outgoing)) <= threshold_deg:
            continue
        dt = min(seconds, 0.5 * (after.t - knot.t))
        speed = math.hypot(knot.x - before.x, knot.y - before.y) / (knot.t - before.t)
        direction = _unit(knot.x - before.x, knot.y - before.y)
        result.append(
            Knot(
                knot.x + direction[0] * speed * dt,
                knot.y + direction[1] * speed * dt,
                knot.t + dt,
                overfly_of=knot.name,
                timed=False,
            )
        )
    result.append(knots[-1])
    return result


def build_plan(
    waypoints: Sequence,
    gate_times: dict,
    projector: Projector,
    lead_in_s: float = 60.0,
    lead_out_s: float = 60.0,
    overfly_turns_deg: Optional[float] = None,
    overfly_s: float = OVERFLY_SECONDS,
) -> Plan:
    """The undisturbed flight: lead-in, every waypoint at its gate time, lead-out.

    Waypoints without a gate time (e.g. curve points) are timed by distance between their timed neighbours.

    Gate lines are perpendicular to the inbound leg, so a track that turns by more than 90 degrees exactly on a
    waypoint touches the gate line and goes back without crossing it. With `overfly_turns_deg` the flight continues
    straight on the inbound heading for `overfly_s` seconds (at most half the time to the next waypoint) past every
    waypoint where the turn is sharper than that many degrees, and turns from there to the next waypoint; the crossing
    time of every gate is unchanged. Without it the flight turns exactly on the waypoints.
    """
    if len(waypoints) < 2:
        raise ValueError("At least two waypoints are needed")
    xy = []
    for waypoint in waypoints:
        point = projector.project_point(waypoint.latitude, waypoint.longitude)
        xy.append((point.projected_x, point.projected_y))
    cumulative = [0.0]
    for a, b in zip(xy, xy[1:]):
        cumulative.append(cumulative[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    timed = [index for index, waypoint in enumerate(waypoints) if waypoint.name in gate_times]
    if len(timed) < 2:
        raise ValueError("At least two waypoints need a gate time")
    reference_time = gate_times[waypoints[timed[0]].name]
    seconds = {index: (gate_times[waypoints[index].name] - reference_time).total_seconds() for index in timed}
    for first, second in zip(timed, timed[1:]):
        if seconds[second] <= seconds[first]:
            raise ValueError(
                f"Gate times are not increasing between {waypoints[first].name} and {waypoints[second].name}"
            )
    average_speed = (cumulative[timed[-1]] - cumulative[timed[0]]) / (seconds[timed[-1]] - seconds[timed[0]])
    times = []
    for index in range(len(waypoints)):
        if index in seconds:
            times.append(seconds[index])
            continue
        before = [i for i in timed if i < index]
        after = [i for i in timed if i > index]
        if before and after:
            a, b = before[-1], after[0]
            fraction = (cumulative[index] - cumulative[a]) / (cumulative[b] - cumulative[a])
            times.append(seconds[a] + fraction * (seconds[b] - seconds[a]))
        elif before:
            times.append(seconds[before[-1]] + (cumulative[index] - cumulative[before[-1]]) / average_speed)
        else:
            times.append(seconds[after[0]] - (cumulative[after[0]] - cumulative[index]) / average_speed)
    knots = [
        Knot(
            point[0],
            point[1],
            t,
            waypoint.name,
            float(getattr(waypoint, "width", 0) or 0) * NAUTICAL_MILE_IN_M,
            timed=index in seconds and bool(getattr(waypoint, "time_check", True)),
            scheduled_t=t,
        )
        for index, (waypoint, point, t) in enumerate(zip(waypoints, xy, times))
    ]
    for first, second in zip(knots, knots[1:]):
        if second.t <= first.t:
            raise ValueError(f"Gate times are not increasing between {first.name} and {second.name}")
    if overfly_turns_deg is not None:
        knots = _with_overflights(knots, overfly_turns_deg, overfly_s)
    first_direction = _unit(knots[1].x - knots[0].x, knots[1].y - knots[0].y)
    first_speed = math.hypot(knots[1].x - knots[0].x, knots[1].y - knots[0].y) / (knots[1].t - knots[0].t)
    last_direction = _unit(knots[-1].x - knots[-2].x, knots[-1].y - knots[-2].y)
    last_speed = math.hypot(knots[-1].x - knots[-2].x, knots[-1].y - knots[-2].y) / (knots[-1].t - knots[-2].t)
    lead_in = Knot(
        knots[0].x - first_direction[0] * first_speed * lead_in_s,
        knots[0].y - first_direction[1] * first_speed * lead_in_s,
        knots[0].t - lead_in_s,
    )
    lead_out = Knot(
        knots[-1].x + last_direction[0] * last_speed * lead_out_s,
        knots[-1].y + last_direction[1] * last_speed * lead_out_s,
        knots[-1].t + lead_out_s,
    )
    return Plan([lead_in, *knots, lead_out], projector, reference_time, overfly_turns_deg, overfly_s)


def sample_plan(
    plan: Plan,
    altitude=1000.0,
    interval_s: float = 1.0,
    sample_offset_s: float = 0.5,
    maximum_positions: int = MAXIMUM_POSITIONS,
) -> list[SimPosition]:
    """Sample the plan at a fixed rate. Sample times are `sample_offset_s + n * interval_s` from the reference time.
    A flight that would have more than `maximum_positions` positions is a FlightTooLongError, before any is made."""
    altitude_at = _altitude_function(altitude)
    knots = plan.knots
    times = [knot.t for knot in knots]
    # The samples are those of the loop below: from the first grid point at or after the start to the last at or before
    # the end (both ends included, with the same tolerance)
    n = math.ceil((times[0] - sample_offset_s) / interval_s - 1e-9)
    last_n = math.floor((times[-1] + 1e-9 - sample_offset_s) / interval_s)
    # The loop below stops at the first sample time past the end: its own test, on the time it computes, decides the
    # last index (the division above can round the other way for a time that is a hair from a grid point)
    while sample_offset_s + (last_n + 1) * interval_s <= times[-1] + 1e-9:
        last_n += 1
    while last_n >= n and sample_offset_s + last_n * interval_s > times[-1] + 1e-9:
        last_n -= 1
    expected = max(0, last_n - n + 1)
    if expected > maximum_positions:
        raise FlightTooLongError(
            f"The flight would last {(times[-1] - times[0]) / 3600.0:.1f} hours and have {expected:,.0f} "
            f"positions, more than the {maximum_positions:,} that a flight may have. Choose a shorter flight."
        )
    positions = []
    for n in range(n, last_n + 1):
        t = sample_offset_s + n * interval_s
        index = min(max(bisect.bisect_right(times, t) - 1, 0), len(knots) - 2)
        start, end = knots[index], knots[index + 1]
        fraction = (t - start.t) / (end.t - start.t)
        x = start.x + fraction * (end.x - start.x)
        y = start.y + fraction * (end.y - start.y)
        length = math.hypot(end.x - start.x, end.y - start.y)
        lat, lon = _xy_to_lat_lon(plan.projector, x, y)
        time = plan.reference_time + datetime.timedelta(seconds=t)
        positions.append(
            SimPosition(
                latitude=lat,
                longitude=lon,
                time=time,
                altitude=float(altitude_at(time)),
                speed=length / (end.t - start.t) / KNOT_IN_MS,
                course=_bearing_deg(end.x - start.x, end.y - start.y) if length > 0 else 0.0,
            )
        )
    return positions


def generate_track(
    waypoints: Sequence,
    gate_times: dict,
    *,
    deviations: Iterable[Deviation] = (),
    altitude=1000.0,
    projector: Optional[Projector] = None,
    lead_in_s: float = 60.0,
    lead_out_s: float = 60.0,
    interval_s: float = 1.0,
    sample_offset_s: float = 0.5,
    overfly_turns_deg: Optional[float] = None,
    overfly_s: float = OVERFLY_SECONDS,
) -> list[SimPosition]:
    """Generate a flight over `waypoints` that crosses each gate at `gate_times[name]`, with `deviations` applied.

    `waypoints` need name, latitude, longitude and (optionally) width in nautical miles - e.g. the result of
    `get_effective_route_waypoints`. `altitude` is a number, an `AltitudeProfile` or a function of the time.
    """
    projector = projector or Projector(waypoints[0].latitude, waypoints[0].longitude)
    plan = build_plan(waypoints, gate_times, projector, lead_in_s, lead_out_s, overfly_turns_deg, overfly_s)
    apply_deviations(plan, deviations)
    plan.validate()
    return sample_plan(plan, altitude, interval_s, sample_offset_s)


# ---------------------------------------------------------------------------------------------------------------------
# Circle flight (task 2.A7)
# ---------------------------------------------------------------------------------------------------------------------


def circle_flight(
    start_point: tuple[float, float],
    centre: tuple[float, float],
    exit_point: tuple[float, float],
    *,
    start_time: datetime.datetime,
    direction: str = "left",
    radius_m=500.0,
    sweep_deg: float = 810.0,
    centre_shift_m: float = 0.0,
    speed_kt: float = 75.0,
    lead_in_m: float = 1500.0,
    lead_out_m: float = 1500.0,
    altitude=1000.0,
    interval_s: float = 1.0,
    sample_offset_s: float = 0.5,
) -> list[SimPosition]:
    """Fly over `start_point` and `centre` in a straight line, circle the centre and leave towards `exit_point`.

    Points are (latitude, longitude). The aircraft continues past the centre to the circle's edge (the entry point on
    the line start point -> centre), then turns `direction` ("left" is counter-clockwise, "right" clockwise) through
    `sweep_deg`. `radius_m` is a number or a function of the angle swept so far in degrees. It then flies straight to
    `exit_point` and `lead_out_m` beyond. `start_time` is the time at the start point. Positions are generated in a
    projection centred on the circle centre. `centre_shift_m` moves the middle of the circle that far along the straight run
    past `centre`: more than the radius and the circle is flown beside `centre`, which is not inside it.
    """
    radius = radius_m if callable(radius_m) else (lambda _angle: float(radius_m))
    projector = Projector(*centre)

    def to_xy(point):
        projected = projector.project_point(*point)
        return projected.projected_x, projected.projected_y

    start_xy, exit_xy = to_xy(start_point), to_xy(exit_point)
    approach = _unit(-start_xy[0], -start_xy[1])  # the centre is at the origin
    entry_bearing = _bearing_deg(*approach)
    sign = -1.0 if direction == "left" else 1.0
    points = [
        (start_xy[0] - approach[0] * lead_in_m, start_xy[1] - approach[1] * lead_in_m),
        start_xy,
        (0.0, 0.0),
    ]
    steps = max(1, math.ceil(sweep_deg))
    for k in range(steps + 1):
        angle = sweep_deg * k / steps
        bearing = math.radians(entry_bearing + sign * angle)
        r = radius(angle)
        points.append(
            (centre_shift_m * approach[0] + r * math.sin(bearing), centre_shift_m * approach[1] + r * math.cos(bearing))
        )
    out = _unit(exit_xy[0] - points[-1][0], exit_xy[1] - points[-1][1])
    points.extend([exit_xy, (exit_xy[0] + out[0] * lead_out_m, exit_xy[1] + out[1] * lead_out_m)])
    deduplicated = [points[0]]
    for point in points[1:]:
        if math.hypot(point[0] - deduplicated[-1][0], point[1] - deduplicated[-1][1]) > 1e-6:
            deduplicated.append(point)
    speed = speed_kt * KNOT_IN_MS
    knots = []
    travelled = 0.0
    start_distance = None
    for index, point in enumerate(deduplicated):
        if index:
            travelled += math.hypot(point[0] - deduplicated[index - 1][0], point[1] - deduplicated[index - 1][1])
        if point == start_xy:
            start_distance = travelled
        knots.append(Knot(point[0], point[1], travelled / speed))
    shift = (start_distance or 0.0) / speed
    for knot in knots:
        knot.t -= shift
    plan = Plan(knots, projector, start_time)
    return sample_plan(plan, altitude, interval_s, sample_offset_s)


# ---------------------------------------------------------------------------------------------------------------------
# Duration flight (task 2.B3)
# ---------------------------------------------------------------------------------------------------------------------


def _standstill(x: float, y: float, start_t: float, end_t: float, *, ending_at_rest_point: bool) -> list[Knot]:
    """The knots of an aircraft standing at (x, y) from `start_t` to `end_t`, as a GPS receiver reports it: the position
    wobbles by up to 1.5 m a second (at most 3 knots, far below any take-off speed) because a receiver never repeats a
    position exactly, and the application drops a position that repeats the one before it, which would remove the
    standstill. A knot every second with offsets 0, 0.5, 1, 1.5, 0, ... m, sampled half a second off the knots, gives
    positions that never equal the one before. The knot at the rest point itself (the last one before the take-off, the
    first one after the landing) is exactly on the point."""
    if end_t <= start_t:
        return [Knot(x, y, end_t)]  # no hold: one knot on the point (two at the same time cannot be sampled)
    count = max(1, round(end_t - start_t))
    step = (end_t - start_t) / count
    knots = []
    for index in range(count + 1):
        offset = 0.5 * ((index - count) % 4 if ending_at_rest_point else index % 4)
        knots.append(Knot(x + offset, y, start_t + index * step))
    return knots


def duration_flight(
    start_point: tuple[float, float],
    landing_point: tuple[float, float],
    *,
    takeoff_time: datetime.datetime,
    airborne_s: float,
    hold_before_s: float = 90.0,
    hold_after_s: float = 90.0,
    altitude=1000.0,
    interval_s: float = 1.0,
    sample_offset_s: float = 0.5,
    via: Sequence[tuple[float, float]] = (),
) -> list[SimPosition]:
    """A flight that stands still at `start_point` for `hold_before_s`, takes off at `takeoff_time`, flies in a straight
    line at constant speed to `landing_point`, touches down `airborne_s` later and stands still for `hold_after_s`.

    The standstills are what a speed-based take-off and landing inference works from; the flight over a gate crosses
    it at the speed that follows from the distance and the airborne time. With `via` (latitude, longitude points) the
    flight passes them in order on the way, still at one constant speed, so that it can cross take-off and landing
    gates and cover a longer distance than the straight line."""
    projector = Projector(*start_point)
    landing = projector.project_point(*landing_point)
    end = (landing.projected_x, landing.projected_y)
    chain = [(0.0, 0.0)]
    for point in via:
        projected = projector.project_point(*point)
        chain.append((projected.projected_x, projected.projected_y))
    chain.append(end)
    total = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(chain, chain[1:]))
    knots = [*_standstill(0.0, 0.0, -hold_before_s, 0.0, ending_at_rest_point=True)]
    travelled = 0.0
    for previous, point in zip(chain, chain[1:-1]):
        travelled += math.hypot(point[0] - previous[0], point[1] - previous[1])
        knots.append(Knot(point[0], point[1], airborne_s * travelled / total))
    knots.extend(_standstill(end[0], end[1], airborne_s, airborne_s + hold_after_s, ending_at_rest_point=False))
    return sample_plan(Plan(knots, projector, takeoff_time), altitude, interval_s, sample_offset_s)
