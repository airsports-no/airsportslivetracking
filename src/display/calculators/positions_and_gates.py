import logging
import math
from datetime import datetime, timedelta
from typing import List, Optional, Sequence, Tuple

from display.calculators.calculator_utilities import travel_bearing_from_track
from display.models.contestant_utility_models import ContestantReceivedPosition
from display.utilities.coordinate_utilities import (
    Projector,
    bearing_difference,
    euclidean_point_to_line_distance,
    fraction_of_leg,
    point_to_line_distance,
)
from display.waypoint import Waypoint

logger = logging.getLogger(__name__)


class Gate:
    def __init__(
        self, gate: Waypoint, expected_time, gate_line_extended: Tuple[Tuple[float, float], Tuple[float, float]]
    ):
        self.waypoint = gate
        self.name = gate.name
        self.gate_line = gate.gate_line  # [[lat,lon],[lat,lon]]
        self.gate_line_infinite = gate.gate_line_infinite
        self.gate_line_extended = gate_line_extended

        self.gate_heading = gate.gate_heading
        self.type = gate.type
        self.latitude = gate.latitude
        self.longitude = gate.longitude
        self.inside_distance = gate.inside_distance
        self.outside_distance = gate.outside_distance
        self.gate_check = gate.gate_check
        self.time_check = gate.time_check
        self.distance = gate.distance_next
        self.bearing = gate.bearing_next
        self.bearing_from_previous = gate.bearing_from_previous
        self.is_procedure_turn = gate.is_procedure_turn
        self.is_steep_turn = gate.is_steep_turn
        self.passing_time = None
        self.extended_passing_time = None
        self.infinite_passing_time = None
        self.infinite_passing_position = None
        self.missed = False
        self.maybe_missed_time = None
        self.maybe_missed_position = None
        self.expected_time = expected_time
        self.projected_gate_line = None
        self.projected_gate_line_infinite = None
        self.projected_gate_line_extended = None
        self.center_x = None
        self.center_y = None
        self.gate_radius = 0

    @property
    def is_visible(self) -> bool:
        return self.waypoint.is_visible

    def pre_project(self, projector: Projector):
        def project_line(line):
            if line is None:
                return None
            return (projector.project_point(line[0][0], line[0][1]), projector.project_point(line[1][0], line[1][1]))

        self.projected_gate_line = project_line(self.gate_line)
        self.projected_gate_line_infinite = project_line(self.gate_line_infinite)
        self.projected_gate_line_extended = project_line(self.gate_line_extended)

        if self.projected_gate_line:
            self.center_x = (self.projected_gate_line[0].projected_x + self.projected_gate_line[1].projected_x) / 2
            self.center_y = (self.projected_gate_line[0].projected_y + self.projected_gate_line[1].projected_y) / 2
            # Calculate half-width (radius) of the gate line
            self.gate_radius = (
                math.sqrt(
                    (self.projected_gate_line[0].projected_x - self.projected_gate_line[1].projected_x) ** 2
                    + (self.projected_gate_line[0].projected_y - self.projected_gate_line[1].projected_y) ** 2
                )
                / 2
            )

    def __str__(self):
        return self.name

    def pass_gate(self, passing_time: datetime, position: ContestantReceivedPosition):
        self.passing_time = passing_time
        self.extended_passing_time = passing_time
        self.infinite_passing_time = passing_time
        self.infinite_passing_position = position

    def pass_extended_gate(self, passing_time: datetime, position: ContestantReceivedPosition):
        self.extended_passing_time = passing_time
        self.infinite_passing_time = passing_time
        self.infinite_passing_position = position

    def pass_infinite_gate(self, passing_time: datetime, position: ContestantReceivedPosition):
        self.infinite_passing_time = passing_time
        self.infinite_passing_position = position

    def has_been_passed(self):
        return self.missed or self.passing_time is not None

    def has_extended_been_passed(self):
        return self.missed or self.extended_passing_time is not None

    def has_infinite_been_passed(self):
        return self.missed or self.infinite_passing_time is not None

    def is_passed_in_correct_direction_bearing_to_next(self, track_bearing) -> bool:
        return abs(bearing_difference(track_bearing, self.gate_heading)) < 90

    def is_passed_in_correct_direction_track(self, track) -> bool:
        # Walks back for a position pair separated by a real baseline (see issue #801) rather
        # than trusting whatever bearing the last two consecutive positions happen to produce -
        # a near-duplicate pair (e.g. a retried/duplicate position report) gives an essentially
        # random bearing, which could wrongly accept or reject a genuine gate crossing.
        bearing = travel_bearing_from_track(track)
        if bearing is None:
            return False
        return self.is_passed_in_correct_direction_bearing_to_next(bearing)

    def get_gate_intersection_time(
        self, projector: Projector, track: Sequence[ContestantReceivedPosition]
    ) -> Optional[datetime]:
        if len(track) > 2:
            # Fast path: check distance to gate center
            # Threshold is gate radius + 500m buffer for aircraft movement between points
            last_pos = track[-1]
            if self.center_x is None:
                raise ValueError(f"Gate {self.name} is not projected")

            p_x = getattr(last_pos, "projected_x", None)
            p_y = getattr(last_pos, "projected_y", None)
            if p_x is None or p_y is None:
                raise ValueError(f"Position at {last_pos.time} is missing projected coordinates")

            dist_sq = (p_x - self.center_x) ** 2 + (p_y - self.center_y) ** 2
            threshold = self.gate_radius + 500
            if dist_sq > threshold**2:
                return None

            return get_intersect_time(
                projector,
                track[-3],
                track[-1],
                self.projected_gate_line[0],
                self.projected_gate_line[1],
            )
        return None

    def get_overflight_time(self, track: Sequence[ContestantReceivedPosition]) -> Optional[datetime]:
        """
        When the track passed the point within the gate's half width, whatever the direction it was flown in: the time
        of the closest approach, if the latest positions hold one. This is the crossing of a gate line as wide as the
        gate, laid square to the direction actually flown, so it needs no route to orient the gate. It is used where the
        gates have no order (2.B2): a gate line laid along an assumed order of the points can lie along the track the
        pilot really flies, and is then never crossed.

        A closest approach is a point on the track nearer the gate's centre than the track on either side of it: the
        foot of the perpendicular from the centre strictly inside a segment between two positions, or a position the
        track comes nearer up to (or no farther) and goes away from after (a sharp turn at the point, or a position on
        the closest approach). The latest two segments and the position between them are looked at, so a closest
        approach is found once the position after it has been received, and every segment is looked at as the track
        grows. Nothing is taken as the closest approach before the track has gone away from it: the gate counts as flown
        at the first time found, so a nearer position after it could not correct it.
        """
        if len(track) < 3:
            return None
        if self.center_x is None:
            raise ValueError(f"Gate {self.name} is not projected")
        points = []
        # The track is a deque (Orchestrator.track), which cannot be sliced
        for position in (track[-3], track[-2], track[-1]):
            p_x = getattr(position, "projected_x", None)
            p_y = getattr(position, "projected_y", None)
            if p_x is None or p_y is None:
                raise ValueError(f"Position at {position.time} is missing projected coordinates")
            points.append((p_x - self.center_x, p_y - self.center_y, position.time))
        radius = self.gate_radius
        distances = [math.hypot(x, y) for x, y, _ in points]
        # Fast path, as in get_gate_intersection_time: positions far from the gate cannot hold a closest approach in it.
        if min(distances[1:]) > radius + 1000:
            return None

        def foot_time(start, finish) -> Optional[datetime]:
            x0, y0, t0 = start
            x1, y1, t1 = finish
            dx, dy = x1 - x0, y1 - y0
            length_sq = dx * dx + dy * dy
            if length_sq == 0:
                return None
            fraction = -(x0 * dx + y0 * dy) / length_sq
            # Strictly inside: a foot on a position is a closest approach only if the track goes away after it, which
            # the test of the position between the segments makes once the next position is in (a later, nearer
            # position would otherwise be too late: the gate is taken as flown at the first one)
            if not 0 < fraction < 1:
                return None
            if math.hypot(x0 + fraction * dx, y0 + fraction * dy) > radius:
                return None
            return round_seconds(t0 + timedelta(seconds=fraction * (t1 - t0).total_seconds()))

        first, middle, last = points
        if (passing_time := foot_time(first, middle)) is not None:
            return passing_time
        # The position between the segments, if the track comes nearer up to it and goes away after it.
        approaching = (middle[0] - first[0]) * middle[0] + (middle[1] - first[1]) * middle[1] <= 0
        receding = (last[0] - middle[0]) * middle[0] + (last[1] - middle[1]) * middle[1] >= 0
        receding = receding and distances[2] > distances[1]
        if distances[1] <= radius and approaching and receding:
            return round_seconds(middle[2])
        return foot_time(middle, last)

    def get_gate_infinite_intersection_time(
        self, projector: Projector, track: Sequence[ContestantReceivedPosition]
    ) -> Optional[datetime]:
        if len(track) > 2:
            if not self.projected_gate_line_infinite:
                raise ValueError(f"Gate {self.name} infinite line is not projected")
            return get_intersect_time(
                projector,
                track[-3],
                track[-1],
                self.projected_gate_line_infinite[0],
                self.projected_gate_line_infinite[1],
            )
        return None

    def get_gate_extended_intersection_time(
        self, projector: Projector, track: Sequence[ContestantReceivedPosition]
    ) -> Optional[datetime]:
        if len(track) > 2 and self.projected_gate_line_extended:
            return get_intersect_time(
                projector,
                track[-3],
                track[-1],
                self.projected_gate_line_extended[0],
                self.projected_gate_line_extended[1],
            )
        return None

    def get_distance_to_gate_line(self, latitude: float, longitude: float, projected_x=None, projected_y=None) -> float:
        """
        Calculates the distance from the current position to the nearest point of the gate line.
        """
        if projected_x is None or projected_y is None:
            raise ValueError(f"Missing projected coordinates for distance check to gate {self.name}")

        if self.projected_gate_line is None:
            raise ValueError(f"Gate {self.name} is not projected")

        return euclidean_point_to_line_distance(
            self.projected_gate_line[0].projected_x,
            self.projected_gate_line[0].projected_y,
            self.projected_gate_line[1].projected_x,
            self.projected_gate_line[1].projected_y,
            projected_x,
            projected_y,
        )


class MultiGate:
    def __init__(self, gates: List[Gate]):
        self.gates: list[Gate] = gates
        self.intersected_gate: Gate | None = None
        self.missed: bool = False

    def pass_gate(self, passing_time: datetime, position: ContestantReceivedPosition, gate: Optional[Gate] = None):
        if gate is not None:
            self.intersected_gate = gate
        assert self.intersected_gate is not None, "Setting passing time when the multi gate has not had an intersection"
        self.intersected_gate.passing_time = passing_time
        self.intersected_gate.extended_passing_time = passing_time
        self.intersected_gate.infinite_passing_time = passing_time
        self.intersected_gate.infinite_passing_position = position

    @property
    def name(self):
        return self.intersected_gate.name if self.intersected_gate is not None else self.gates[0].name

    def has_been_passed(self) -> bool:
        return self.missed or any(gate.has_been_passed() for gate in self.gates)

    def set_expected_time(self, expected_time: datetime):
        for gate in self.gates:
            gate.expected_time = expected_time

    def get_gate_intersection_time(
        self, projector: Projector, track: Sequence[ContestantReceivedPosition]
    ) -> Optional[datetime]:
        for gate in self.gates:
            intersection_time = gate.get_gate_intersection_time(projector, track)
            if intersection_time is not None:
                gate.passing_time = intersection_time
                gate.extended_passing_time = intersection_time
                gate.infinite_passing_time = intersection_time
                gate.infinite_passing_position = track[-1]
                self.intersected_gate = gate
                return intersection_time
        return None


def round_seconds(stamp: datetime) -> datetime:
    if stamp.microsecond >= 500000:
        return stamp.replace(microsecond=0) + timedelta(seconds=1)
    return stamp.replace(microsecond=0)


def get_intersect_time(
    projector: Projector,
    track_segment_start: ContestantReceivedPosition,
    track_segment_finish: ContestantReceivedPosition,
    gate_start,
    gate_finish,
) -> Optional[datetime]:
    # intersection = line_intersect(track_segment_start.longitude, track_segment_start.latitude,
    #                               track_segment_finish.longitude,
    #                               track_segment_finish.latitude, gate_start[1], gate_start[0], gate_finish[1],
    #                               gate_finish[0])
    intersection = projector.intersect(
        track_segment_start,
        track_segment_finish,
        gate_start,
        gate_finish,
    )

    if intersection:
        fraction = fraction_of_leg(
            (track_segment_start.latitude, track_segment_start.longitude),
            (track_segment_finish.latitude, track_segment_finish.longitude),
            intersection,
        )
        time_difference = (track_segment_finish.time - track_segment_start.time).total_seconds()
        intersection_time = track_segment_start.time + timedelta(seconds=fraction * time_difference)
        # logger.info("Previous position time: {}".format(track_segment_start.time))
        # logger.info("Next position time: {}".format(track_segment_finish.time))
        # logger.info("Time difference is: {}".format(time_difference))
        # logger.info("Fraction is: {}".format(fraction))
        # logger.info("Which gives the time: {}".format(intersection_time))
        logger.info("Actual intersection time: {}".format(intersection_time))
        return round_seconds(intersection_time)
    return None
