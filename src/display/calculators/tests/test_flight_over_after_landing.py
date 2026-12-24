"""
When a flight is over (Orchestrator.update_flight_ended): the aircraft stands still for a minute after it has been seen
flying, not merely after any gate event. Crossing the take-off gate on the runway and then holding (traffic, a run-up,
an aborted take-off), or a gate missed while still on the ground, does not end it. The decision comes from the
positions alone, so a live calculator and a recalculation of the same positions stop at the same position
(ContestantProcessor.score_position) and write the same results.
"""

import dataclasses
import datetime
import functools
from queue import Empty
from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase

from display.calculators.calculator import GateMissedEvent, LandingPassedEvent, TakeoffPassedEvent
from display.calculators.calculator_output import calculator_output
from display.calculators.contestant_processor import ContestantProcessor
from display.calculators.orchestrator import (
    AIRBORNE_SAMPLE_COUNT,
    LANDED_SAMPLE_COUNT,
    LANDED_SPEED_THRESHOLD_KT,
    Orchestrator,
)
from display.calculators.tests.flight_simulator import (
    SimPosition,
    add_contestant,
    build_task,
    duration_flight,
    landing_area_feature,
    local_point,
    precision_route_geojson,
    runway_gate_feature,
)
from display.calculators.tests.synthetic_helpers import make_position
from display.calculators.tests.test_calculator_output import (
    PROCESSOR_PATCHES,
    START,
    ContestantFixture,
    FakeClock,
)
from display.models import Contestant, ContestantReceivedPosition
from display.models.contestant_track import ContestantTrack
from display.services.synthetic_flight_choices import synthetic_flight_for
from display.utilities.coordinate_utilities import Projector
from display.utilities.task_types import DURATION, LANDING
from redis_queue import RedisEmpty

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

    def fly(self, count: int, speed: float, interpolated: bool = False):
        for _ in range(count):
            position = make_position(
                self.projector, 60.0, 11.0, T0 + datetime.timedelta(seconds=self.seconds), speed=speed
            )
            position.interpolated = interpolated
            self.orchestrator.calculate_score(position)
            self.seconds += 1

    def position(self):
        return make_position(self.projector, 60.0, 11.0, T0 + datetime.timedelta(seconds=self.seconds))

    def takeoff_gate_passed(self):
        gate = MagicMock()
        gate.waypoint.on_curved_segment = False
        position = self.position()
        self.orchestrator.handle_event(TakeoffPassedEvent(gate, position, position.time))

    def landing_gate_passed(self, ends_flight: bool = True):
        gate = MagicMock()
        gate.waypoint.on_curved_segment = False
        position = self.position()
        self.orchestrator.handle_event(LandingPassedEvent(gate, position, position.time, ends_flight=ends_flight))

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

    def test_a_landing_inferred_during_a_hold_after_the_takeoff_gate_does_not_end_the_flight(self):
        """SpeedInferredTakeoffLandingCalculator infers a landing after a minute at rest behind an authored take-off
        gate: it is scored, but the flight is not over."""
        self.takeoff_gate_passed()
        self.fly(LANDED_SAMPLE_COUNT, 0)
        self.landing_gate_passed()
        self.fly(2 * LANDED_SAMPLE_COUNT, 0)
        self.assertFalse(self.orchestrator.flight_ended)
        # The flight that follows ends at rest, not at once when the aircraft is seen flying.
        self.fly(AIRBORNE_SAMPLE_COUNT + 10, 80)
        self.assertFalse(self.orchestrator.flight_ended)
        self.fly(LANDED_SAMPLE_COUNT, 0)
        self.assertTrue(self.orchestrator.flight_ended)

    def test_a_landing_gate_after_flying_ends_the_flight_there(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.landing_gate_passed()
        self.fly(1, 40, interpolated=True)  # the crossing itself may be on an interpolated position
        self.assertTrue(self.orchestrator.flight_ended)
        self.assertTrue(self.orchestrator.flight_ended_at_landing)

    def test_a_round_of_a_landing_task_does_not_end_the_flight(self):
        """The landing line of a landing task is crossed once per touch-and-go round; the flight ends at rest."""
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.landing_gate_passed(ends_flight=False)
        self.fly(AIRBORNE_SAMPLE_COUNT, 60)
        self.assertFalse(self.orchestrator.flight_ended)
        self.fly(LANDED_SAMPLE_COUNT, 0)
        self.assertTrue(self.orchestrator.flight_ended)
        self.assertFalse(self.orchestrator.flight_ended_at_landing)

    def test_a_minute_at_rest_is_not_a_landing(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.fly(LANDED_SAMPLE_COUNT, 0)
        self.assertTrue(self.orchestrator.flight_ended)
        self.assertFalse(self.orchestrator.flight_ended_at_landing)

    def test_one_fast_fix_after_a_gap_is_not_flying(self):
        """The positions interpolated over the gap copy the speed of the fix after it; they do not count."""
        self.takeoff_gate_passed()
        self.fly(3 * AIRBORNE_SAMPLE_COUNT, 60, interpolated=True)
        self.fly(1, 60)
        self.fly(2 * LANDED_SAMPLE_COUNT, 0)
        self.assertFalse(self.orchestrator.flight_ended)
        self.assertFalse(self.orchestrator.has_been_airborne)

    def test_one_slow_fix_after_a_gap_is_not_a_minute_at_rest(self):
        self.takeoff_gate_passed()
        self.fly(AIRBORNE_SAMPLE_COUNT, 80)
        self.fly(2 * LANDED_SAMPLE_COUNT, 0, interpolated=True)
        self.fly(1, 0)
        self.assertFalse(self.orchestrator.flight_ended)
        self.fly(LANDED_SAMPLE_COUNT - 1, 0)
        self.assertTrue(self.orchestrator.flight_ended)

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


LANDING_GATE_AFTER_FP_M = 1000.0


def finish_point(geojson) -> tuple[float, float]:
    (feature,) = [feature for feature in geojson["features"] if feature["properties"].get("name") == "FP"]
    longitude, latitude = feature["geometry"]["coordinates"]
    return latitude, longitude


def landing_gate_task():
    """flight_task with a landing gate LANDING_GATE_AFTER_FP_M east of the finish point (the lead-out crosses it)."""
    geojson = precision_route_geojson(start=SP)
    geojson["features"].append(runway_gate_feature("takeoff", SP, TAKEOFF_GATE_ALONG_M))
    geojson["features"].append(runway_gate_feature("landing", finish_point(geojson), LANDING_GATE_AFTER_FP_M))
    return build_task(geojson, name="Flight over landing gate task")


def landing_gate_flight(task):
    """The route flown, on through the landing gate, and coming to rest; and the index of the first position past
    the landing gate."""
    track = task.generate_track(lead_in_s=300)
    landed = track + standstill(track[-1], 2 * LANDED_SAMPLE_COUNT, speed=0)
    gate_longitude = local_point(finish_point(task.editable_route.route), LANDING_GATE_AFTER_FP_M)[1]
    crossing = next(index for index, position in enumerate(landed) if position.longitude > gate_longitude)
    return landed, crossing


DURATION_TAKEOFF_GATE_ALONG_M = 100.0


def duration_task():
    """A 2.B3 task with an authored take-off gate and no landing gate: SpeedInferredTakeoffLandingCalculator infers
    the landing (its `airborne` is set by the take-off gate alone)."""
    features = [
        runway_gate_feature("takeoff", SP, DURATION_TAKEOFF_GATE_ALONG_M),
        landing_area_feature(SP, (17000, 19000), (-500, 500)),
    ]
    return build_task(
        {"type": "FeatureCollection", "features": features},
        task_subtype=DURATION,
        scorecard_shortcut="CIMA Duration",
        name="Flight over duration task",
    )


def duration_flight_with_hold(task):
    """Stands still, takes off across the take-off gate, holds for HOLD_SECONDS just after it (the speed profile infers
    a landing there), then flies 18 km at about 58 kt and comes to rest."""
    track = duration_flight(SP, local_point(SP, 18000.0), takeoff_time=task.contestant.takeoff_time, airborne_s=600)
    gate_longitude = local_point(SP, DURATION_TAKEOFF_GATE_ALONG_M)[1]
    crossing = next(index for index, position in enumerate(track) if position.longitude > gate_longitude)
    hold_from = crossing + 2
    shift = datetime.timedelta(seconds=HOLD_SECONDS + 1)
    return (
        track[: hold_from + 1]
        + standstill(track[hold_from], HOLD_SECONDS)
        + [dataclasses.replace(position, time=position.time + shift) for position in track[hold_from + 1 :]]
    )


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


class LandingGateTest(TestCase):
    def test_a_landing_gate_after_a_flight_ends_it_there(self):
        task = landing_gate_task()
        self.assertEqual(len(task.route.landing_gates), 1)
        landed, crossing = landing_gate_flight(task)
        result = task.run(landed)
        self.assertEqual(result.positions_scored, crossing + 1)
        self.assertTrue(any(message.message.startswith("passed landing gate") for message in result.messages))


class SpeedInferredLandingDuringAHoldTest(TestCase):
    def test_the_flight_is_scored_until_the_aircraft_rests_after_flying(self):
        task = duration_task()
        held = duration_flight_with_hold(task)
        result = task.run(held)
        rest = next(
            index for index in range(len(held) - 1, 0, -1) if held[index - 1].speed >= LANDED_SPEED_THRESHOLD_KT
        )
        self.assertEqual(result.positions_scored, rest + LANDED_SAMPLE_COUNT)


class AgreementCase(ContestantFixture):
    """A live calculator and a recalculation of the same positions stop at the same position and end with the same
    database (the pattern of test_calculator_output.CalculatorOutputTest)."""

    make_task = staticmethod(flight_task)

    def setUp(self):
        self.task = self.make_task()
        self.navigation_task = self.task.navigation_task
        if not hasattr(self.navigation_task, "tasktest"):
            self.navigation_task.create_results_service_test()
            self.navigation_task.refresh_from_db()
        self.contestants = [self.task.contestant, add_contestant(self.task).contestant]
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
        self.assertEqual(self.state(batch), self.state(live))
        self.assertEqual(batch_processor.score, live_processor.score)
        self.assertTrue(self.state(live)["score_log"])
        return live_scored


class LiveAndRecalculationAgreeTest(AgreementCase, TestCase):
    def test_a_hold_after_the_takeoff_gate(self):
        track, held, landed = flights(self.task)
        self.assertEqual(self.assert_agree(held), len(held))

    def test_a_landing_after_flying(self):
        track, held, landed = flights(self.task)
        self.assertEqual(self.assert_agree(landed), len(track) + LANDED_SAMPLE_COUNT)


class LiveAndRecalculationAgreeOnADurationFlightTest(AgreementCase, TestCase):
    """A landing the speed profile infers during a hold behind the take-off gate ends neither."""

    make_task = staticmethod(duration_task)

    def test_a_hold_after_the_takeoff_gate(self):
        held = duration_flight_with_hold(self.task)
        scored = self.assert_agree(held)
        self.assertGreater(scored, len(held) - 90)
        self.assertLess(scored, len(held))


class LiveAndRecalculationAgreeAtALandingGateTest(AgreementCase, TestCase):
    """Both end at the landing gate; only the live calculator brings the finished-by time forward."""

    make_task = staticmethod(landing_gate_task)

    def test_a_landing_gate_after_flying(self):
        # A tracking window around now, as a live contestant has it.
        now = datetime.datetime.now(datetime.timezone.utc)
        later = now + datetime.timedelta(hours=1)
        for contestant in self.contestants:
            Contestant.objects.filter(pk=contestant.pk).update(
                tracker_start_time=now - datetime.timedelta(hours=1),
                takeoff_time=now - datetime.timedelta(minutes=30),
                finished_by_time=later,
            )
            contestant.refresh_from_db()
        landed, crossing = landing_gate_flight(self.task)
        self.assertEqual(self.assert_agree(landed), crossing + 1)
        live, batch = (Contestant.objects.get(pk=contestant.pk) for contestant in self.contestants)
        self.assertGreaterEqual(live.finished_by_time, now)  # brought forward to the wall-clock time of the landing
        self.assertLess(live.finished_by_time, later - datetime.timedelta(minutes=30))
        self.assertEqual(batch.finished_by_time, later)


class FlightEndedAtLandingOutputTest(ContestantFixture, TestCase):
    """CalculatorOutput.flight_ended_at_landing: what a live calculator did when a landing ended the flight."""

    def output(self, live: bool):
        contestant = self.contestants[0]
        return calculator_output(contestant, live=live, recalculate=not live), contestant

    def test_a_live_calculator_brings_the_finished_by_time_forward_to_now(self):
        output, contestant = self.output(live=True)
        before = datetime.datetime.now(datetime.timezone.utc)
        output.flight_ended_at_landing(datetime.timedelta(0))
        finished_by_time = Contestant.objects.get(pk=contestant.pk).finished_by_time
        self.assertGreaterEqual(finished_by_time, before)
        self.assertLessEqual(finished_by_time, datetime.datetime.now(datetime.timezone.utc))

    def test_an_earlier_deadline_an_organiser_set_meanwhile_is_kept(self):
        output, contestant = self.output(live=True)
        earlier = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)
        Contestant.objects.filter(pk=contestant.pk).update(finished_by_time=earlier)  # the processor's copy is older
        output.flight_ended_at_landing(datetime.timedelta(0))
        self.assertEqual(Contestant.objects.get(pk=contestant.pk).finished_by_time, earlier)

    def test_a_failure_is_logged_and_ignored(self):
        output, contestant = self.output(live=True)
        before = Contestant.objects.get(pk=contestant.pk).finished_by_time
        with patch.object(Contestant, "save", side_effect=ValidationError("invalid")):
            with self.assertLogs("display.calculators.calculator_output", level="ERROR"):
                output.flight_ended_at_landing(datetime.timedelta(0))
        self.assertEqual(Contestant.objects.get(pk=contestant.pk).finished_by_time, before)

    def test_a_replay_leaves_the_finished_by_time(self):
        output, contestant = self.output(live=False)
        before = Contestant.objects.get(pk=contestant.pk).finished_by_time
        output.flight_ended_at_landing(datetime.timedelta(0))
        self.assertEqual(Contestant.objects.get(pk=contestant.pk).finished_by_time, before)


class LiveAndRecalculationAgreeOnALandingTaskTest(AgreementCase, TestCase):
    """A landing task crosses its landing line once per approach: every approach is scored, in both modes."""

    @staticmethod
    def make_task():
        return build_task(
            {"type": "FeatureCollection", "features": [runway_gate_feature("landing", SP, 2000.0, 150.0, "LDG")]},
            task_type=LANDING,
            scorecard_shortcut="Landing",
            name="Flight over landing task",
        )

    def test_three_approaches(self):
        flight = synthetic_flight_for(self.task.contestant, rounds=3)
        self.contestants = [Contestant.objects.get(pk=contestant.pk) for contestant in self.contestants]
        self.assert_agree(flight.positions)
        for contestant in self.contestants:
            entries = self.state(contestant)["score_log"]
            self.assertEqual(len([entry for entry in entries if entry["score_type"] == "landing_line"]), 3)


class RunStopsWhenTheFlightIsOverTest(ContestantFixture, TransactionTestCase):
    """What run() does when the orchestrator finds the flight over at the third of six positions: a live calculator
    stores and sends what it scored and then ends; a recalculation scores no more, but stores the rest of the track
    (some recalculations rebuild a track from the stored positions) and ends with its positions. Either way the
    positions are stored before the track is marked finished, and only scored positions are sent."""

    END_AT = 3

    def run_processor(self, contestant, live: bool, at_landing: bool = False):
        contestant = Contestant.objects.get(pk=contestant.pk)
        events = []

        def stored():
            return ContestantReceivedPosition.objects.filter(contestant=contestant).count()

        orchestrator = MagicMock(flight_ended=False, flight_ended_at_landing=False)

        def calculate_score(position):
            events.append(("scored", position.time))
            if len([event for event in events if event[0] == "scored"]) == self.END_AT:
                orchestrator.flight_ended = True
                orchestrator.flight_ended_at_landing = at_landing

        orchestrator.calculate_score.side_effect = calculate_score
        pending = [
            {
                "device_time": START + datetime.timedelta(seconds=second),
                "latitude": 60.0 + second / 1000,
                "longitude": 11.0,
                "speed": 100,
                "course": 0.0,
                "altitude": 0.0,
                "attributes": {"batteryLevel": 100, "course": 0.0},
                "id": second,
                "deviceId": "output-device-1",
            }
            for second in range(1, 7)
        ] + [None]
        queue = MagicMock()

        def pop(*args, **kwargs):
            if not pending:
                raise RedisEmpty()
            return pending.pop(0)

        queue.pop.side_effect = pop
        queue.size = 0
        replaced = ("Thread", "calculator_factory", "RedisQueue")
        patches = [patcher for patcher in PROCESSOR_PATCHES if patcher.attribute not in replaced] + [
            patch("display.calculators.contestant_processor.calculator_factory", return_value=orchestrator),
            patch("display.calculators.contestant_processor.WebsocketFacade"),
            patch("display.calculators.contestant_processor.RedisQueue", return_value=queue),
            patch("display.calculators.contestant_processor.is_termination_requested", return_value=None),
            patch.object(
                ContestantTrack,
                "set_calculator_finished",
                autospec=True,
                side_effect=lambda track: events.append(("finished", stored())),
            ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        if live:
            processor = ContestantProcessor(contestant, live_processing=True)
        else:
            processor = ContestantProcessor(contestant, live_processing=False, recalculate=True)
        processor.output.send_positions = lambda positions: events.append(
            ("sent", [position.time for position in positions])
        )
        processor.run()
        return events, stored()

    def assert_stop(self, events, stored, expected_stored):
        scored = [event[1] for event in events if event[0] == "scored"]
        self.assertEqual(len(scored), self.END_AT)
        sent = [time for event in events if event[0] == "sent" for time in event[1]]
        self.assertEqual(sent, scored)  # the scored positions, the last one included, and nothing after it
        finished = [event for event in events if event[0] == "finished"]
        self.assertEqual(finished, [("finished", expected_stored)])  # stored before the track is marked finished
        self.assertEqual(stored, expected_stored)

    def test_a_live_calculator_stores_and_sends_what_it_scored_and_ends(self):
        events, stored = self.run_processor(self.contestants[0], live=True)
        self.assert_stop(events, stored, self.END_AT)

    def test_a_recalculation_stores_the_rest_of_the_track_unscored(self):
        events, stored = self.run_processor(self.contestants[0], live=False)
        self.assert_stop(events, stored, 6)

    def test_a_live_calculator_brings_the_finished_by_time_forward_at_a_landing(self):
        contestant = self.contestants[0]
        before = datetime.datetime.now(datetime.timezone.utc)
        events, stored = self.run_processor(contestant, live=True, at_landing=True)
        self.assert_stop(events, stored, self.END_AT)
        finished_by_time = Contestant.objects.get(pk=contestant.pk).finished_by_time
        self.assertGreaterEqual(finished_by_time, before)  # the wall-clock time of the landing
        self.assertLessEqual(finished_by_time, datetime.datetime.now(datetime.timezone.utc))

    def test_a_failure_to_save_the_finished_by_time_does_not_stop_the_shutdown(self):
        contestant = self.contestants[0]
        save = Contestant.save

        def failing_save(instance, *args, **kwargs):
            if kwargs.get("update_fields") == ["finished_by_time"]:
                raise ValidationError("invalid")
            return save(instance, *args, **kwargs)

        with patch.object(Contestant, "save", autospec=True, side_effect=failing_save):
            events, stored = self.run_processor(contestant, live=True, at_landing=True)
        self.assert_stop(events, stored, self.END_AT)

    def test_a_recalculation_leaves_the_finished_by_time_at_a_landing(self):
        contestant = self.contestants[0]
        before = Contestant.objects.get(pk=contestant.pk).finished_by_time
        events, stored = self.run_processor(contestant, live=False, at_landing=True)
        self.assert_stop(events, stored, 6)
        self.assertEqual(Contestant.objects.get(pk=contestant.pk).finished_by_time, before)

    def test_a_minute_at_rest_leaves_the_finished_by_time(self):
        contestant = self.contestants[0]
        before = Contestant.objects.get(pk=contestant.pk).finished_by_time
        self.run_processor(contestant, live=True)
        self.assertEqual(Contestant.objects.get(pk=contestant.pk).finished_by_time, before)
