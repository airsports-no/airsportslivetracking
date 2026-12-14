"""A calculator's full-state websocket messages (score log, annotations, basic information) are coalesced: at most one
of each kind per interval, the trailing one sent even when nothing more happens, everything flushed at the end; a
recalculation only sends progress every few seconds and at the end. Every send is the complete current state."""

import threading
import time
from queue import Queue
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

import websocket_channels
from display.calculators import full_state_send_coalescer
from display.calculators.contestant_processor import ContestantProcessor
from display.calculators.full_state_send_coalescer import (
    ANNOTATIONS,
    BASIC_INFORMATION,
    RECALCULATION_PROGRESS_SEND_SECONDS,
    SCORE_LOG,
    SCORE_SEND_COALESCE_SECONDS,
    FullStateSendCoalescer,
)
from display.calculators.position_send_batcher import PositionSendBatcher


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def sends(facade, method):
    return getattr(facade, method).call_count


def make(live=True):
    clock = FakeClock()
    facade = MagicMock()
    contestant = SimpleNamespace(pk=1)
    return FullStateSendCoalescer(contestant, facade, live=live, clock=clock), facade, clock, contestant


class LiveCoalescingTest(SimpleTestCase):
    def test_a_burst_sends_once_at_once_and_once_after_the_interval(self):
        coalescer, facade, clock, contestant = make()
        for _ in range(5):
            coalescer.request(SCORE_LOG)
            clock.now += 0.1
        facade.transmit_score_log_entry.assert_called_once_with(contestant, immediate=True)
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        clock.now = 1000.0 + SCORE_SEND_COALESCE_SECONDS
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        # Nothing new: no further send
        clock.now += 10
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertIsNone(coalescer.seconds_until_due())

    def test_isolated_changes_are_sent_at_once(self):
        coalescer, facade, clock, _ = make()
        for _ in range(3):
            coalescer.request(SCORE_LOG)
            clock.now += SCORE_SEND_COALESCE_SECONDS + 1
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 3)

    def test_each_kind_has_its_own_interval(self):
        coalescer, facade, clock, _ = make()
        coalescer.request(SCORE_LOG)
        coalescer.request(ANNOTATIONS)
        coalescer.request(BASIC_INFORMATION)
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        self.assertEqual(sends(facade, "transmit_annotations"), 1)
        self.assertEqual(sends(facade, "transmit_basic_information"), 1)
        clock.now += 0.5
        coalescer.request(ANNOTATIONS)
        self.assertEqual(coalescer.seconds_until_due(), SCORE_SEND_COALESCE_SECONDS - 0.5)
        clock.now += SCORE_SEND_COALESCE_SECONDS
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        self.assertEqual(sends(facade, "transmit_annotations"), 2)

    def test_flush_sends_what_is_pending_and_nothing_else(self):
        coalescer, facade, clock, _ = make()
        coalescer.request(SCORE_LOG)
        coalescer.request(SCORE_LOG)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertEqual(sends(facade, "transmit_annotations"), 0)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)

    def test_send_all_now_sends_every_kind_and_clears_what_is_pending(self):
        coalescer, facade, clock, _ = make()
        coalescer.request(SCORE_LOG)
        coalescer.request(SCORE_LOG)
        coalescer.send_all_now()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertEqual(sends(facade, "transmit_annotations"), 1)
        self.assertEqual(sends(facade, "transmit_basic_information"), 1)
        clock.now += 60
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)

    def test_a_failing_send_stays_pending_and_is_sent_after_the_interval(self):
        coalescer, facade, clock, _ = make()
        facade.transmit_score_log_entry.side_effect = RuntimeError("database gone")
        with self.assertLogs(full_state_send_coalescer.logger, "ERROR"):
            coalescer.request(SCORE_LOG)
        # Not retried in a tight loop: the attempt counts as the last send
        self.assertEqual(coalescer.seconds_until_due(), SCORE_SEND_COALESCE_SECONDS)
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        facade.transmit_score_log_entry.side_effect = None
        clock.now += SCORE_SEND_COALESCE_SECONDS
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertIsNone(coalescer.seconds_until_due())

    def test_a_failing_send_is_sent_by_the_final_flush(self):
        coalescer, facade, clock, _ = make()
        facade.transmit_annotations.side_effect = [RuntimeError("database gone"), None]
        with self.assertLogs(full_state_send_coalescer.logger, "ERROR"):
            coalescer.request(ANNOTATIONS)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_annotations"), 2)
        self.assertIsNone(coalescer.seconds_until_due())

    def test_the_final_flush_calls_back_before_each_send(self):
        coalescer, facade, clock, _ = make()
        order = []
        facade.transmit_score_log_entry.side_effect = lambda *args, **kwargs: order.append("score_log")
        facade.transmit_annotations.side_effect = lambda *args, **kwargs: order.append("annotations")
        coalescer.request(SCORE_LOG)
        coalescer.request(ANNOTATIONS)
        coalescer.request(SCORE_LOG)
        coalescer.request(ANNOTATIONS)
        order.clear()
        coalescer.flush(before_send=lambda: order.append("heartbeat"))
        self.assertEqual(order, ["heartbeat", "score_log", "heartbeat", "annotations"])

    def test_a_failing_write_before_the_send_leaves_the_kind_pending(self):
        clock = FakeClock()
        facade = MagicMock()
        hook = MagicMock(side_effect=[RuntimeError("database down"), None])
        coalescer = FullStateSendCoalescer(SimpleNamespace(pk=1), facade, live=False, clock=clock, before_each_send=hook)
        coalescer.request(SCORE_LOG)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 0)
        self.assertEqual(coalescer.seconds_until_due(), full_state_send_coalescer.RECALCULATION_PROGRESS_SEND_SECONDS)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        self.assertIsNone(coalescer.seconds_until_due())

    def test_the_heartbeat_is_renewed_before_each_send(self):
        clock = FakeClock()
        facade = MagicMock()
        order = []
        facade.transmit_score_log_entry.side_effect = lambda *args, **kwargs: order.append("score_log")
        facade.transmit_annotations.side_effect = lambda *args, **kwargs: order.append("annotations")
        facade.transmit_basic_information.side_effect = lambda *args, **kwargs: order.append("basic_information")
        coalescer = FullStateSendCoalescer(
            SimpleNamespace(pk=1), facade, live=True, clock=clock, heartbeat=lambda: order.append("heartbeat")
        )
        coalescer.request(SCORE_LOG)
        coalescer.send_all_now()
        coalescer.request(ANNOTATIONS)
        coalescer.request(BASIC_INFORMATION)
        coalescer.flush()
        self.assertEqual(
            order,
            ["heartbeat", "score_log"]
            + ["heartbeat", "score_log", "heartbeat", "annotations", "heartbeat", "basic_information"]
            + ["heartbeat", "annotations", "heartbeat", "basic_information"],
        )

    def test_the_final_flush_starts_no_send_after_its_time_limit(self):
        coalescer, facade, clock, _ = make()
        for kind in (SCORE_LOG, ANNOTATIONS, BASIC_INFORMATION):
            coalescer.request(kind)
            coalescer.request(kind)

        def slow_send(*args, **kwargs):
            clock.now += 15

        facade.transmit_score_log_entry.side_effect = slow_send
        facade.transmit_annotations.side_effect = slow_send
        with self.assertLogs(full_state_send_coalescer.logger, "WARNING"):
            coalescer.flush(time_limit=20)
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertEqual(sends(facade, "transmit_annotations"), 2)
        self.assertEqual(sends(facade, "transmit_basic_information"), 1)


class RecalculationTest(SimpleTestCase):
    def test_sends_progress_every_few_seconds_and_the_rest_at_the_end(self):
        coalescer, facade, clock, _ = make(live=False)
        for _ in range(20):
            coalescer.request(SCORE_LOG)
            coalescer.request(ANNOTATIONS)
            clock.now += 0.1
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 0)
        clock.now = 1000.0 + RECALCULATION_PROGRESS_SEND_SECONDS
        coalescer.request(SCORE_LOG)
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
        coalescer.poll()
        self.assertEqual(sends(facade, "transmit_annotations"), 1)
        coalescer.request(SCORE_LOG)
        coalescer.flush()
        self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        self.assertEqual(sends(facade, "transmit_annotations"), 1)
        self.assertEqual(sends(facade, "transmit_basic_information"), 0)


class WebsocketFacadeHandsOverTest(SimpleTestCase):
    def setUp(self):
        self.contestant = SimpleNamespace(pk=4242)
        self.coalescer = MagicMock()
        websocket_channels.coalesce_full_state_sends(self.contestant.pk, self.coalescer)
        self.addCleanup(websocket_channels.stop_coalescing_full_state_sends, self.contestant.pk, self.coalescer)

    def test_the_per_change_sends_only_tell_the_coalescer(self):
        facade = websocket_channels.WebsocketFacade()
        with patch.object(facade, "_safe_group_send") as send:
            facade.transmit_score_log_entry(self.contestant)
            facade.transmit_annotations(self.contestant)
            facade.transmit_basic_information(self.contestant)
        send.assert_not_called()
        self.assertEqual(
            [call.args[0] for call in self.coalescer.request.call_args_list],
            [SCORE_LOG, ANNOTATIONS, BASIC_INFORMATION],
        )

    def test_other_contestants_and_after_stopping_send_directly(self):
        other = SimpleNamespace(pk=4243)
        self.assertFalse(websocket_channels._handed_to_coalescer(other, SCORE_LOG))
        websocket_channels.stop_coalescing_full_state_sends(self.contestant.pk, MagicMock())  # not ours: stays
        self.assertTrue(websocket_channels._handed_to_coalescer(self.contestant, SCORE_LOG))
        websocket_channels.stop_coalescing_full_state_sends(self.contestant.pk, self.coalescer)
        self.assertFalse(websocket_channels._handed_to_coalescer(self.contestant, SCORE_LOG))


def bare_processor(coalescer):
    processor = object.__new__(ContestantProcessor)
    processor.contestant = coalescer.contestant
    processor.full_state_sends = coalescer
    processor.position_sends = PositionSendBatcher(coalescer.contestant, coalescer.websocket_facade, live=coalescer.live)
    processor.score_processing_queue = Queue()
    processor.output = MagicMock()  # its database writes are not part of these tests
    return processor


class ProcessorTest(SimpleTestCase):
    def test_the_score_thread_sends_the_trailing_state_without_further_entries(self):
        facade = MagicMock()
        with patch.object(full_state_send_coalescer, "SCORE_SEND_COALESCE_SECONDS", 0.2):
            coalescer = FullStateSendCoalescer(SimpleNamespace(pk=1), facade, live=True)
        processor = bare_processor(coalescer)
        processor.update_score_from_thread = lambda message: coalescer.request(SCORE_LOG)
        thread = threading.Thread(target=processor.score_updater_thread, daemon=True)
        thread.start()
        try:
            for _ in range(3):
                processor.score_processing_queue.put("entry")
            processor.score_processing_queue.join()
            self.assertEqual(sends(facade, "transmit_score_log_entry"), 1)
            deadline = time.monotonic() + 3
            while sends(facade, "transmit_score_log_entry") < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(sends(facade, "transmit_score_log_entry"), 2)
        finally:
            processor.score_processing_queue.put(None)
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())

    def test_run_coalesces_meanwhile_and_flushes_at_the_end(self):
        facade = MagicMock()
        coalescer = FullStateSendCoalescer(SimpleNamespace(pk=4244), facade, live=False)
        processor = bare_processor(coalescer)
        seen = {}

        def fake_run():
            seen["registered"] = websocket_channels._full_state_coalescers.get(4244) is coalescer
            websocket_channels.WebsocketFacade().transmit_score_log_entry(coalescer.contestant)
            websocket_channels.WebsocketFacade().transmit_basic_information(coalescer.contestant)
            raise RuntimeError("calculator crashed")

        processor._run = fake_run
        # The calculator's "running" marker (renewed, then released at the end) is not part of this test
        with (
            patch("display.calculators.contestant_processor.calculator_is_alive"),
            patch("display.calculators.contestant_processor.calculator_is_terminated"),
            self.assertRaises(RuntimeError),
        ):
            processor.run()
        self.assertTrue(seen["registered"])
        self.assertNotIn(4244, websocket_channels._full_state_coalescers)
        facade.transmit_score_log_entry.assert_called_once_with(coalescer.contestant, immediate=True)
        facade.transmit_basic_information.assert_called_once_with(coalescer.contestant, immediate=True)
        facade.transmit_annotations.assert_not_called()
