import datetime
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from multiprocessing import Queue
from typing import TYPE_CHECKING, List, Optional, Sequence, Tuple

from display.calculators.update_score_message import UpdateScoreMessage
from display.models import Contestant, Route, Scorecard
from display.models.contestant_utility_models import ContestantReceivedPosition
from display.utilities.cima_scoring_config import CimaScoringConfig

if TYPE_CHECKING:
    from display.calculators.positions_and_gates import Gate
    from display.utilities.coordinate_utilities import Projector


logger = logging.getLogger(__name__)


@dataclass
class OrchestratorState:
    last_gate: Optional["Gate"]
    last_visible_gate: Optional["Gate"]
    next_gate: Optional["Gate"]
    in_range_of_gate: Optional["Gate"]
    projector: "Projector"
    has_passed_finishpoint: bool
    recalculation_completed: bool
    enroute: bool = True
    has_any_gate_passed: bool = False
    has_all_gates_passed: bool = False
    has_landed: bool = False
    estimated_next_timed_gate: Optional["Gate"] = None
    estimated_crossing_time: Optional[datetime.datetime] = None


class OrchestratorEvent:
    def __init__(self, position: ContestantReceivedPosition):
        self.position = position


class GateMissedEvent(OrchestratorEvent):
    def __init__(
        self,
        previous_gate: Optional["Gate"],
        gate: "Gate",
        position: ContestantReceivedPosition,
        event_time: Optional[datetime.datetime] = None,
    ):
        super().__init__(position)
        self.previous_gate = previous_gate
        self.gate = gate
        self.event_time = event_time


class TakeoffPassedEvent(OrchestratorEvent):
    def __init__(
        self,
        gate: "Gate",
        position: ContestantReceivedPosition,
        intersection_time: datetime.datetime,
        previous_gate: Optional["Gate"] = None,
        ends_flight: bool = True,
    ):
        super().__init__(position)
        self.gate = gate
        self.intersection_time = intersection_time
        self.previous_gate = previous_gate
        # A landing that ends the flight (after airborne evidence, see Orchestrator.update_flight_ended). False for a
        # crossing of the landing line of a landing task, flown several times in one flight (touch-and-go rounds).
        self.ends_flight = ends_flight


class LandingPassedEvent(OrchestratorEvent):
    def __init__(
        self,
        gate: "Gate",
        position: ContestantReceivedPosition,
        intersection_time: datetime.datetime,
        previous_gate: Optional["Gate"] = None,
        ends_flight: bool = True,
    ):
        super().__init__(position)
        self.gate = gate
        self.intersection_time = intersection_time
        self.previous_gate = previous_gate
        # A landing that ends the flight (after airborne evidence, see Orchestrator.update_flight_ended). False for a
        # crossing of the landing line of a landing task, flown several times in one flight (touch-and-go rounds).
        self.ends_flight = ends_flight


class GatePassedEvent(OrchestratorEvent):
    def __init__(
        self,
        gate: "Gate",
        position: ContestantReceivedPosition,
        intersection_time: datetime.datetime,
        previous_gate: Optional["Gate"] = None,
        ends_flight: bool = True,
    ):
        super().__init__(position)
        self.gate = gate
        self.intersection_time = intersection_time
        self.previous_gate = previous_gate
        # A landing that ends the flight (after airborne evidence, see Orchestrator.update_flight_ended). False for a
        # crossing of the landing line of a landing task, flown several times in one flight (touch-and-go rounds).
        self.ends_flight = ends_flight


class StartingLinePassedEvent(GatePassedEvent):
    def __init__(
        self,
        gate: "Gate",
        position: ContestantReceivedPosition,
        intersection_time: datetime.datetime,
    ):
        super().__init__(gate, position, intersection_time, previous_gate=None)


class StartingLineExtendedPassedWrongDirectionEvent(OrchestratorEvent):
    def __init__(self, gate: "Gate", position: ContestantReceivedPosition):
        super().__init__(position)
        self.gate = gate


class PokerGatePassedEvent(OrchestratorEvent):
    def __init__(
        self,
        gate: "Gate",
        position: ContestantReceivedPosition,
        passing_time: Optional[datetime.datetime] = None,
    ):
        super().__init__(position)
        self.gate = gate
        # The (interpolated) time of the closest approach of the track to the gate's centre
        self.passing_time = passing_time if passing_time is not None else position.time


class AdaptiveStartEvent(OrchestratorEvent):
    def __init__(
        self,
        intersection_time: datetime.datetime,
        position: ContestantReceivedPosition,
        gate_times: Optional[dict] = None,
    ):
        super().__init__(position)
        self.intersection_time = intersection_time
        self.gate_times = gate_times


class EstimationUpdatedEvent(OrchestratorEvent):
    def __init__(self, gate: "Gate", estimated_time: datetime.datetime, position: ContestantReceivedPosition):
        super().__init__(position)
        self.gate = gate
        self.estimated_time = estimated_time


class InRangeUpdatedEvent(OrchestratorEvent):
    def __init__(self, gate: Optional["Gate"], position: ContestantReceivedPosition):
        super().__init__(position)
        self.gate = gate


class NextGateExpectedEvent(OrchestratorEvent):
    def __init__(self, gate: Optional["Gate"], position: Optional[ContestantReceivedPosition] = None):
        super().__init__(position)
        self.gate = gate


class FinishLinePassedEvent(OrchestratorEvent):
    def __init__(
        self,
        last_gate: "Gate",
        track: Sequence[ContestantReceivedPosition],
        event_time: Optional[datetime.datetime] = None,
    ):
        super().__init__(track[-1] if track else None)
        self.last_gate = last_gate
        self.track = track
        self.event_time = event_time


class Calculator(ABC):
    """
    Abstract class that defines the interface for all calculator types
    """

    def __init__(
        self,
        contestant: "Contestant",
        scorecard: "Scorecard",
        route: "Route",
        score_processing_queue: Queue,
        live_processing: bool = True,
        projector: "Projector" = None,
    ):
        self.contestant = contestant
        self.scorecard = scorecard
        self.route = route
        self.score_processing_queue = score_processing_queue
        self.live_processing = live_processing
        self.projector = projector
        if self.projector is None:
            raise ValueError("Projector must be provided to the calculator")

        logger.debug(f"{contestant}: Starting calculator {self}")

    @property
    def cima_config(self) -> CimaScoringConfig:
        # A property, not a value cached at __init__ time: matches the "read-time adapter"
        # semantics of the getattr(self.scorecard, ...) calls this replaced, which always read
        # self.scorecard's current state rather than a snapshot from construction.
        return CimaScoringConfig.from_scorecard(self.scorecard)

    def percentage_penalty_fields(self, percentage: float) -> Tuple[str, float]:
        """
        The (kind, points) of a message that costs `percentage` percent of the task score. In the quality model it is a
        percentage penalty, taken from the final task score. A task of the penalties model has no task score to take a
        percentage from, so the penalty is the same share of what the task is worth (its task value, 250 for the circle)
        as flat points.
        """
        from display.calculators.update_score_message import PENALTY, PERCENTAGE_PENALTY
        from display.services.task_scoring import scoring_parameters

        parameters = scoring_parameters(self.contestant.navigation_task)
        if parameters.is_quality:
            return PERCENTAGE_PENALTY, percentage
        return PENALTY, percentage / 100.0 * (parameters.score_scale or parameters.task_value)

    def update_score(self, update_score_message: UpdateScoreMessage) -> None:
        self.score_processing_queue.put_nowait(update_score_message)

    def get_danger_level_and_accumulated_score(
        self, track: Sequence[ContestantReceivedPosition]
    ) -> Tuple[float, float]:
        return 0, 0

    @abstractmethod
    def finalise(self, track: Sequence[ContestantReceivedPosition]):
        pass

    def calculate_enroute(
        self,
        track: Sequence[ContestantReceivedPosition],
        state: OrchestratorState,
    ) -> List[OrchestratorEvent]:
        return []

    def calculate_outside_route(
        self,
        track: Sequence[ContestantReceivedPosition],
        state: OrchestratorState,
    ) -> List[OrchestratorEvent]:
        return []

    def passed_finishpoint(self, event: FinishLinePassedEvent):
        pass

    def on_gate_missed(self, event: GateMissedEvent):
        pass

    def on_gate_passed(self, event: GatePassedEvent):
        pass

    def on_takeoff_passed(self, event: TakeoffPassedEvent):
        pass

    def on_landing_passed(self, event: LandingPassedEvent):
        pass

    def on_starting_line_passed(self, event: StartingLinePassedEvent):
        pass

    def on_starting_line_extended_passed_wrong_direction(self, event: StartingLineExtendedPassedWrongDirectionEvent):
        pass

    def on_poker_gate_passed(self, event: PokerGatePassedEvent):
        pass

    def on_adaptive_start(self, event: AdaptiveStartEvent):
        pass

    def on_next_gate_expected(self, event: NextGateExpectedEvent):
        pass
