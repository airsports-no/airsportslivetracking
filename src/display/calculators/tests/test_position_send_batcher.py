"""A recalculation sends its positions in batches (at most one message per interval, at most N positions a message, in
time order, all flushed at the end and before each full-state send); a live calculator sends at once, as before."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from display.calculators.full_state_send_coalescer import FullStateSendCoalescer
from display.calculators.position_send_batcher import (
    MAX_POSITIONS_PER_MESSAGE,
    RECALCULATION_POSITION_BATCH_SECONDS,
    PositionSendBatcher,
)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def positions(first, count):
    return [SimpleNamespace(n=n) for n in range(first, first + count)]


def sent(facade):
    return [[p.n for p in call.args[1]] for call in facade.transmit_navigation_task_position_data.call_args_list]


def make(live):
    clock = FakeClock()
    facade = MagicMock()
    return PositionSendBatcher(SimpleNamespace(pk=1), facade, live=live, clock=clock), facade, clock


class PositionSendBatcherTest(SimpleTestCase):
    def test_live_sends_every_add_at_once(self):
        batcher, facade, _ = make(True)
        batcher.add(positions(0, 1))
        batcher.add(positions(1, 2))
        self.assertEqual(sent(facade), [[0], [1, 2]])
        batcher.flush()
        self.assertEqual(len(sent(facade)), 2)

    def test_recalculation_sends_once_per_interval_with_everything_since(self):
        batcher, facade, clock = make(False)
        for n in range(5):
            batcher.add(positions(n, 1))
            clock.now += RECALCULATION_POSITION_BATCH_SECONDS / 4
        # the fifth add came after a full interval since the start: one message with all positions so far
        self.assertEqual(sent(facade), [[0, 1, 2, 3, 4]])
        batcher.add(positions(5, 1))
        self.assertEqual(len(sent(facade)), 1)
        batcher.flush()
        self.assertEqual(sent(facade), [[0, 1, 2, 3, 4], [5]])

    def test_large_batch_is_split_in_time_order(self):
        batcher, facade, clock = make(False)
        total = 2 * MAX_POSITIONS_PER_MESSAGE + 7
        for n in range(total):
            batcher.add(positions(n, 1))
        clock.now += RECALCULATION_POSITION_BATCH_SECONDS
        batcher.add([])
        batcher.add(positions(total, 1))
        messages = sent(facade)
        self.assertEqual([len(m) for m in messages], [MAX_POSITIONS_PER_MESSAGE] * 2 + [8])
        self.assertEqual([n for m in messages for n in m], list(range(total + 1)))

    def test_flush_sends_the_rest_once_and_nothing_when_empty(self):
        batcher, facade, _ = make(False)
        batcher.add(positions(0, 3))
        batcher.flush()
        batcher.flush()
        self.assertEqual(sent(facade), [[0, 1, 2]])

    def test_failed_send_does_not_stop_the_other_chunks(self):
        batcher, facade, _ = make(False)
        facade.transmit_navigation_task_position_data.side_effect = [RuntimeError("down"), None]
        batcher.add(positions(0, MAX_POSITIONS_PER_MESSAGE + 1))
        batcher.flush()
        self.assertEqual(len(sent(facade)), 2)

    def test_the_heartbeat_is_renewed_before_each_message_of_a_flush(self):
        clock = FakeClock()
        facade = MagicMock()
        order = []
        facade.transmit_navigation_task_position_data.side_effect = lambda contestant, chunk: order.append(len(chunk))
        batcher = PositionSendBatcher(
            SimpleNamespace(pk=1), facade, live=False, clock=clock, before_send=lambda: order.append("heartbeat")
        )
        batcher.add(positions(0, MAX_POSITIONS_PER_MESSAGE + 1))
        batcher.flush()
        self.assertEqual(order, ["heartbeat", MAX_POSITIONS_PER_MESSAGE, "heartbeat", 1])

    def test_a_failing_heartbeat_does_not_stop_the_flush(self):
        batcher, facade, _ = make(False)
        batcher.before_send = MagicMock(side_effect=RuntimeError("redis down"))
        batcher.add(positions(0, 3))
        batcher.flush()
        self.assertEqual(sent(facade), [[0, 1, 2]])

    def test_a_live_calculator_sends_its_single_messages_without_renewing_the_heartbeat(self):
        batcher, facade, _ = make(True)
        batcher.before_send = MagicMock()
        batcher.add(positions(0, 2))
        self.assertEqual(sent(facade), [[0, 1]])
        batcher.before_send.assert_not_called()

    def test_a_slow_flush_still_sends_every_position_renewing_the_heartbeat_before_each_message(self):
        clock = FakeClock()
        facade = MagicMock()
        order = []

        def slow_send(contestant, chunk):
            clock.now += 25
            order.append(len(chunk))

        facade.transmit_navigation_task_position_data.side_effect = slow_send
        batcher = PositionSendBatcher(
            SimpleNamespace(pk=1), facade, live=False, clock=clock, before_send=lambda: order.append("heartbeat")
        )
        batcher.add(positions(0, 2 * MAX_POSITIONS_PER_MESSAGE + 1))
        batcher.flush()
        self.assertEqual(
            order,
            ["heartbeat", MAX_POSITIONS_PER_MESSAGE, "heartbeat", MAX_POSITIONS_PER_MESSAGE, "heartbeat", 1],
        )

    def test_full_state_send_flushes_pending_positions_first(self):
        clock = FakeClock()
        facade = MagicMock()
        calls = []
        facade.transmit_navigation_task_position_data.side_effect = lambda *a: calls.append("positions")
        facade.transmit_score_log_entry.side_effect = lambda *a, **k: calls.append("score")
        batcher = PositionSendBatcher(SimpleNamespace(pk=1), facade, live=False, clock=clock)
        coalescer = FullStateSendCoalescer(
            SimpleNamespace(pk=1), facade, live=False, clock=clock, before_each_send=batcher.flush
        )
        batcher.add(positions(0, 3))
        coalescer.request("score_log")
        coalescer.flush()
        self.assertEqual(calls, ["positions", "score"])


class ProcessorTest(SimpleTestCase):
    def test_run_flushes_pending_positions_when_the_calculator_crashes(self):
        from display.calculators.contestant_processor import ContestantProcessor

        clock = FakeClock()
        facade = MagicMock()
        contestant = SimpleNamespace(pk=4245)
        processor = object.__new__(ContestantProcessor)
        processor.contestant = contestant
        processor.position_sends = PositionSendBatcher(contestant, facade, live=False, clock=clock)
        processor.full_state_sends = FullStateSendCoalescer(contestant, facade, live=False, clock=clock)
        processor.output = MagicMock()  # its database writes are not part of this test

        def fake_run():
            processor.position_sends.add(positions(0, 4))
            raise RuntimeError("calculator crashed")

        processor._run = fake_run
        # The calculator's "running" marker (renewed, then released at the end) is not part of this test
        with (
            patch("display.calculators.contestant_processor.calculator_is_alive"),
            patch("display.calculators.contestant_processor.calculator_is_terminated"),
            self.assertRaises(RuntimeError),
        ):
            processor.run()
        self.assertEqual(sent(facade), [[0, 1, 2, 3]])
