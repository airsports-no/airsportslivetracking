import datetime
import logging
import math
from queue import Queue
from typing import List, Optional, Sequence, Tuple

from display.calculators.calculator import (
    Calculator,
    FinishLinePassedEvent,
    GateMissedEvent,
    OrchestratorEvent,
    OrchestratorState,
    PokerGatePassedEvent,
)
from display.calculators.calculator_utilities import closest_approach_of_segment_to_point
from display.calculators.positions_and_gates import Gate
from display.models import Contestant, PlayingCard, Route, Scorecard
from display.models.contestant_utility_models import ContestantReceivedPosition

logger = logging.getLogger(__name__)

# Two consecutive positions are only treated as a flown segment when they are at most this far apart in time. Both the
# live and the recalculation/uploaded-track paths go through ContestantProcessor, which interpolates every missing
# second (without any upper limit) before the calculators see a position, so this and the speed limit below only apply
# to input that has not been interpolated (e.g. calculators driven directly, as in the unit tests). A long reception
# gap is NOT stopped by it in practice: the interpolation has already bridged it.
POKER_MAX_SEGMENT_GAP = datetime.timedelta(seconds=30)
# The segment is ignored if it implies a faster ground speed than this (a GPS jump, not a flight): about 485 knots.
POKER_MAX_SEGMENT_SPEED_MS = 250.0


class PokerCalculator(Calculator):
    """ """

    def calculate_outside_route(
        self, track: Sequence[ContestantReceivedPosition], state: OrchestratorState
    ) -> List[OrchestratorEvent]:
        return self.check_distance(track[-1], state, track[-2] if len(track) > 1 else None)

    def finalise(self, track: Sequence[ContestantReceivedPosition]):
        pass

    def get_danger_level_and_accumulated_score(
        self, track: Sequence[ContestantReceivedPosition]
    ) -> Tuple[float, float]:
        return 0, 0

    def get_last_non_secret_gate(self, last_gate: "Gate") -> Optional["Gate"]:
        from display.utilities.gate_definitions import SECRETPOINT
        
        # If no last_gate provided, try to find the first one from our list
        gate_to_start_from = last_gate
        if gate_to_start_from is None:
            if hasattr(self, "gates") and self.gates:
                gate_to_start_from = self.gates[0]
            else:
                return None

        started = False
        for gate in reversed(self.gates):
            if not started and gate == gate_to_start_from:
                started = True
            if started and gate.type != SECRETPOINT:
                return gate
        
        return gate_to_start_from

    def create_gates(self) -> List["Gate"]:
        """
        Helper function to create gates from the waypoints defined in a route
        """
        from display.calculators.positions_and_gates import Gate
        from display.utilities.route_building_utilities import calculate_extended_gate

        waypoints = self.contestant.navigation_task.route.waypoints
        expected_times = self.contestant.gate_times
        gates = []
        for item in waypoints:  # type: Waypoint
            # Dummy gates are not part of the actual route
            if item.type != "dummy" and not getattr(item, "on_curved_segment", False):
                gates.append(
                    Gate(
                        item,
                        expected_times[item.name],
                        calculate_extended_gate(item, self.scorecard),
                    )
                )
        return gates

    def initiate_gates(self):
        self.gates = self.create_gates()
        for gate in self.gates:
            gate.pre_project(self.projector)

    def __init__(
        self,
        contestant: "Contestant",
        scorecard: "Scorecard",
        route: "Route",
        score_processing_queue: Queue,
        live_processing: bool = True,
        projector=None,
    ):
        super().__init__(
            contestant,
            scorecard,
            route,
            score_processing_queue,
            live_processing=live_processing,
            projector=projector,
        )
        self.initiate_gates()
        self.waypoint_names = [gate.name for gate in self.gates]
        self.passed_gates = set()

    def on_gate_missed(self, event: GateMissedEvent):
        pass

    def passed_finishpoint(self, event: FinishLinePassedEvent):
        pass

    def calculate_enroute(
        self,
        track: Sequence[ContestantReceivedPosition],
        state: OrchestratorState,
    ) -> List[OrchestratorEvent]:
        return self.check_distance(track[-1], state, track[-2] if len(track) > 1 else None)

    def check_distance(
        self,
        position: ContestantReceivedPosition,
        state: OrchestratorState,
        previous_position: Optional[ContestantReceivedPosition] = None,
    ) -> List[OrchestratorEvent]:
        """
        A gate is passed when the track comes within the gate radius (half the gate width) of the waypoint: either the
        position itself is inside the circle, or the segment from the previous position to this one cuts it.
        """
        p_x = getattr(position, "projected_x", None)
        p_y = getattr(position, "projected_y", None)

        if p_x is None or p_y is None:
            return []

        segment = self.usable_segment(previous_position, position)
        events = []
        for gate in self.gates:
            if gate.name in self.passed_gates or gate.center_x is None or gate.center_y is None:
                continue
            if segment is not None:
                distance, fraction = closest_approach_of_segment_to_point(
                    segment[0], segment[1], p_x, p_y, gate.center_x, gate.center_y
                )
                passing_time = previous_position.time + (position.time - previous_position.time) * fraction
            else:
                distance = math.hypot(p_x - gate.center_x, p_y - gate.center_y)
                passing_time = position.time
            # gate.gate_radius represents half the gate width
            if distance <= gate.gate_radius:
                self.passed_gates.add(gate.name)
                events.append(PokerGatePassedEvent(gate, position, passing_time))
        # One segment can cross several gates, in any order: the cards are dealt in the order the gates were crossed
        # (the order the replay shows them), so each card's score change is the one the hand had at that moment.
        events.sort(key=lambda event: event.passing_time)
        return events

    @staticmethod
    def usable_segment(
        previous: Optional[ContestantReceivedPosition], current: ContestantReceivedPosition
    ) -> Optional[Tuple[float, float]]:
        """
        Returns the projected start (x, y) of the segment previous -> current if the two positions can be treated as a
        flown straight line: close enough in time and with a plausible ground speed. Otherwise None.
        """
        if previous is None or previous.projected_x is None or previous.projected_y is None:
            return None
        seconds = (current.time - previous.time).total_seconds()
        if seconds <= 0 or current.time - previous.time > POKER_MAX_SEGMENT_GAP:
            return None
        length = math.hypot(current.projected_x - previous.projected_x, current.projected_y - previous.projected_y)
        if length / seconds > POKER_MAX_SEGMENT_SPEED_MS:
            return None
        return previous.projected_x, previous.projected_y

    def on_poker_gate_passed(self, event: PokerGatePassedEvent):
        # Assign a random card when a poker gate is passed
        try:
            waypoint_index = self.waypoint_names.index(event.gate.name)
        except ValueError:
            waypoint_index = 0

        PlayingCard.add_contestant_card(
            self.contestant,
            PlayingCard.get_random_unique_card(self.contestant),
            event.gate.name,
            waypoint_index,
            pos=event.position,
            # The crossing time, never "now": the same in live scoring and in recalculation
            time=event.passing_time,
        )
