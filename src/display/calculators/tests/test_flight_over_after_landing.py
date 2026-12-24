"""
When a flight is over (Orchestrator.update_flight_ended): the aircraft stands still for a minute after it has been seen
flying, not merely after any gate event. Crossing the take-off gate on the runway and then holding (traffic, a run-up,
an aborted take-off), or a gate missed while still on the ground, does not end it. The decision comes from the
positions alone, so a live calculator and a recalculation of the same positions stop at the same position
(ContestantProcessor.score_position) and write the same results.
"""

import datetime
import functools
from queue import Empty
from unittest.mock import MagicMock, patch

from django.test import TestCase

from display.calculators.calculator import GateMissedEvent, TakeoffPassedEvent
from display.calculators.calculator_output import calculator_output
from display.calculators.contestant_processor import ContestantProcessor
from display.calculators.orchestrator import (
    AIRBORNE_SAMPLE_COUNT,
    LANDED_SAMPLE_COUNT,
    Orchestrator,
)
from display.calculators.tests.flight_simulator import (
    SimPosition,
    add_contestant,
    build_task,
    local_point,
    precision_route_geojson,
    runway_gate_feature,
)
from display.calculators.tests.synthetic_helpers import make_position
from display.calculators.tests.test_calculator_output import PROCESSOR_PATCHES, ContestantFixture, FakeClock
from display.utilities.coordinate_utilities import Projector

T0 = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)
SP = (60.0, 11.0)
# The take-off gate, 10 km before the starting point (the route is flown east from it).
TAKEOFF_GATE_ALONG_M = -10000.0
HOLD_SECONDS = 90  # longer than LANDED_SAMPLE_COUNT: the old rule ended the flight here


class FlightOverRuleTest(TestCase):
    """The rule itself, on an orchestrator without calculators."""

    def setUp(self):
        contestant = MagicMock()
        contestant.adaptive_start = False
        contestant.navigation_task.route.waypoints = []
        self.projector = Projector(60, 11)
        with patch("display.calculators.orchestrator.WebsocketFacade"):
            self.orchestrator = Orchestrator(contestant, MagicMock(), [], projector=self.projector)
        self.seconds = 0

    def fly(self, count: int, speed: float):
        for _ in range(count):
            self.orchestrator.calculate_score(
                make_position(self.projector, 60.0, 11.0, T0 + datetime.timedelta(seconds=self.seconds), speed=speed)
            )
            self.seconds += 1

    def position(self):
        return make_position(self.projector, 60.0, 11.0, T0 + datetime.timedelta(seconds=self.seconds))

    def takeoff_gate_passed(self):
        gate = MagicMock()
        gate.waypoint.on_curved_segment = False
        position = self.position()
        self.orchestrator.handle_event(TakeoffPassedEvent(gate, position, position.time))

    def gate_missed(self):
        gate = MagicMock()
        gate.type = "tp"
        gate.waypoint.on_curved_segment = False
        self.orchestrator.handle_event(GateMissedEvent(None, gate, self.position()))

    def test_a_hold_after_the_takeoff_gate_does_not_end_the_flight(self):
        self.takeoff_gate_passed()
        self.fly(5, 45)  # the rest of the take-off run, then the take-off is aborted
        self.fly(3 * LANDED_SAMPLE_COUNT, 0)
        self.assertFalse(self.orchestrator.flight_ended)

    def test_a_missed_gate_without_flying_does_not_end_the_flight(self):
        self.gate_missed()
        self.fly(3 * LANDED_SAMPLE_COUNT, 2)
        self.assertFalse(self.orchestrator.flight_ended)

    def test_landing_after_flying_ends_the_flight_after_a_minute_at_rest(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.fly(LANDED_SAMPLE_COUNT - 1, 3)
        self.assertFalse(self.orchestrator.flight_ended)
        self.fly(1, 3)
        self.assertTrue(self.orchestrator.flight_ended)

    def test_a_missed_gate_and_then_flying_arms_the_rule(self):
        self.gate_missed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.fly(LANDED_SAMPLE_COUNT, 0)
        self.assertTrue(self.orchestrator.flight_ended)

    def test_flying_before_any_gate_event_does_not_count(self):
        """Airborne evidence counts from the first gate event on: a flight before it (a ferry flight in, say) does
        not arm the rule for a hold after the take-off gate."""
        self.fly(10 * AIRBORNE_SAMPLE_COUNT, 90)
        self.fly(2 * LANDED_SAMPLE_COUNT, 0)
        self.takeoff_gate_passed()
        self.fly(2 * LANDED_SAMPLE_COUNT, 0)
        self.assertFalse(self.orchestrator.flight_ended)

    def test_a_short_burst_of_speed_is_not_flying(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT - 1, 60)
        self.fly(1, 10)
        self.fly(AIRBORNE_SAMPLE_COUNT - 1, 60)
        self.fly(2 * LANDED_SAMPLE_COUNT, 0)
        self.assertFalse(self.orchestrator.flight_ended)

    def test_a_short_stop_after_flying_does_not_end_the_flight(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.fly(LANDED_SAMPLE_COUNT - 1, 0)
        self.fly(1, 10)
        self.fly(LANDED_SAMPLE_COUNT - 1, 0)
        self.assertFalse(self.orchestrator.flight_ended)


def standstill(at: SimPosition, count: int, speed: float = 1.0) -> list[SimPosition]:
    """`count` positions one second apart after `at`, standing at its place (a receiver's wobble of up to 1.5 m, so
    that no position repeats the one before)."""
    positions = []
    for index in range(1, count + 1):
        latitude, longitude = local_point((at.latitude, at.longitude), 0.0, 0.5 * (index % 4))
        positions.append(
            SimPosition(
                latitude=latitude,
                longitude=longitude,
                time=at.time + datetime.timedelta(seconds=index),
                altitude=at.altitude,
                speed=speed,
                course=at.course,
            )
        )
    return positions


def flight_task():
    geojson = precision_route_geojson(start=SP)
    geojson["features"].append(runway_gate_feature("takeoff", SP, TAKEOFF_GATE_ALONG_M))
    return build_task(geojson, name="Flight over task")


def flights(task):
    """(the route flown, the same with a hold just after the take-off gate, the route flown and then a landing)."""
    track = task.generate_track(lead_in_s=300)
    gate_longitude = local_point(SP, TAKEOFF_GATE_ALONG_M)[1]
    crossing = next(index for index, position in enumerate(track) if position.longitude > gate_longitude)
    hold_from = crossing + 3
    # The hold replaces the positions of its time: afterwards the flight goes on where the route had it by then, still
    # well before the starting point, so the gates are crossed at the same times.
    held = track[: hold_from + 1] + standstill(track[hold_from], HOLD_SECONDS) + track[hold_from + HOLD_SECONDS + 1 :]
    landed = track + standstill(track[-1], 2 * LANDED_SAMPLE_COUNT, speed=0)
    return track, held, landed


class SimulatedFlightOverTest(TestCase):
    """The rule on whole flights through the real calculators (flight_simulator.run_flight stops as the processor
    does)."""

    def setUp(self):
        self.task = flight_task()
        self.track, self.held, self.landed = flights(self.task)
        self.assertEqual(len(self.task.route.takeoff_gates), 1)

    def test_a_hold_after_the_takeoff_gate_is_scored_to_the_end(self):
        flown = self.task.run(self.track)
        held = self.task.run(self.held)
        self.assertEqual(held.positions_scored, len(self.held))
        self.assertIn("FP", [message.gate.name for message in held.messages])
        self.assertEqual(held.summary(), flown.summary())
        self.assertEqual(held.score, flown.score)

    def test_a_landing_after_flying_ends_the_flight_a_minute_later(self):
        flown = self.task.run(self.track)
        landed = self.task.run(self.landed)
        self.assertEqual(landed.positions_scored, len(self.track) + LANDED_SAMPLE_COUNT)
        self.assertEqual(landed.summary(), flown.summary())
        self.assertEqual(landed.score, flown.score)


class LiveAndRecalculationAgreeTest(ContestantFixture, TestCase):
    """A live calculator and a recalculation of the same positions stop at the same position and end with the same
    database (the pattern of test_calculator_output.CalculatorOutputTest)."""

    def setUp(self):
        self.task = flight_task()
        self.navigation_task = self.task.navigation_task
        if not hasattr(self.navigation_task, "tasktest"):
            self.navigation_task.create_results_service_test()
            self.navigation_task.refresh_from_db()
        self.contestants = [self.task.contestant, add_contestant(self.task).contestant]
        self.track, self.held, self.landed = flights(self.task)
        replaced = ("calculator_factory",)
        # Every websocket facade of the real calculators too: with threading.Thread patched (PROCESSOR_PATCHES), a real
        # send (async_to_sync) would wait for a thread that never starts.
        facades = (
            "contestant_processor",
            "orchestrator",
            "gate_calculator",
            "takeoff_and_landing_gate_calculator",
        )
        for patcher in [p for p in PROCESSOR_PATCHES if p.attribute not in replaced] + [
            patch(f"display.calculators.{module}.WebsocketFacade") for module in facades
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def processor(self, contestant, live: bool) -> ContestantProcessor:
        with patch(
            "display.calculators.contestant_processor.calculator_output",
            functools.partial(calculator_output, clock=FakeClock()),
        ):
            if live:
                return ContestantProcessor(contestant, live_processing=True)
            return ContestantProcessor(contestant, live_processing=False, recalculate=True)

    def apply_scores(self, processor):
        while True:
            try:
                message = processor.score_processing_queue.get_nowait()
            except Empty:
                return
            processor.update_score_from_thread(message)

    def run_flight(self, processor, positions) -> int:
        """What run() does with each position (the score thread's work done in between); the number scored."""
        scored = 0
        to_save = []
        for position in positions:
            received = position.to_received_position(processor.contestant)
            scored += 1
            stop = processor.score_position(received, to_save)
            self.apply_scores(processor)
            if stop:
                break
        processor.orchestrator.finished_processing()
        self.apply_scores(processor)
        processor.output.finish()
        return scored

    def assert_agree(self, positions) -> int:
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        live_scored = self.run_flight(live_processor, positions)
        batch_scored = self.run_flight(batch_processor, positions)
        self.assertEqual(live_scored, batch_scored)
        self.assertEqual(live_processor.track_terminated, batch_processor.track_terminated)
        self.assertEqual(self.state(batch), self.state(live))
        self.assertEqual(batch_processor.score, live_processor.score)
        self.assertTrue(self.state(live)["score_log"])
        return live_scored

    def test_a_hold_after_the_takeoff_gate(self):
        self.assertEqual(self.assert_agree(self.held), len(self.held))

    def test_a_landing_after_flying(self):
        self.assertEqual(self.assert_agree(self.landed), len(self.track) + LANDED_SAMPLE_COUNT)
