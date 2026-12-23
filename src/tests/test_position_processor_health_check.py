"""check_connection() must always schedule its next run, so one Redis blip cannot end the health check."""

import time
from unittest.mock import patch

import pytest
import redis

import position_processor


@pytest.fixture
def mocks(monkeypatch):
    monkeypatch.setattr(position_processor, "disconnected_time", None)
    with (
        patch("position_processor.threading.Timer") as timer,
        patch("position_processor.probes") as probes,
        patch("position_processor.cache") as cache,
        patch.object(position_processor.child_supervision, "children_healthy", return_value=True) as children,
    ):
        cache.get.return_value = time.time()
        yield timer, probes, cache, children


def assert_rescheduled_once(timer):
    timer.assert_called_once_with(position_processor.CONNECTION_CHECK_INTERVAL, position_processor.check_connection)
    timer.return_value.start.assert_called_once_with()


def test_redis_timeout_still_reschedules_and_is_not_alive(mocks, caplog):
    timer, probes, cache, _ = mocks
    cache.get.side_effect = redis.exceptions.TimeoutError("Timeout reading from socket")
    position_processor.check_connection()
    assert_rescheduled_once(timer)
    assert (True,) not in [c.args for c in probes.liveness.call_args_list]
    assert [r for r in caplog.records if r.levelname == "ERROR" and "Connection check failed" in r.getMessage()]


def test_children_check_raising_still_reschedules_and_is_not_alive(mocks):
    timer, probes, _, children = mocks
    children.side_effect = RuntimeError("boom")
    position_processor.check_connection()
    assert_rescheduled_once(timer)
    assert (True,) not in [c.args for c in probes.liveness.call_args_list]


def test_healthy_tick_marks_alive_and_reschedules_once(mocks):
    timer, probes, _, _ = mocks
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(True)
    assert_rescheduled_once(timer)


def test_blip_then_recovery_marks_alive_again(mocks):
    timer, probes, cache, _ = mocks
    cache.get.side_effect = [redis.exceptions.TimeoutError("blip"), time.time()]
    position_processor.check_connection()
    position_processor.check_connection()
    assert [c.args for c in probes.liveness.call_args_list] == [(True,)]
    assert timer.call_count == 2


def test_stale_debug_key_is_not_alive(mocks):
    timer, probes, cache, _ = mocks
    cache.get.return_value = time.time() - 1000
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)
    assert_rescheduled_once(timer)


def test_missing_debug_key_is_not_alive(mocks):
    timer, probes, cache, _ = mocks
    cache.get.return_value = None
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)
    assert_rescheduled_once(timer)


def test_disconnected_websocket_is_not_alive(mocks, monkeypatch):
    timer, probes, _, _ = mocks
    monkeypatch.setattr(position_processor, "disconnected_time", time.time() - 400)
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)
    assert_rescheduled_once(timer)


def test_unhealthy_children_is_not_alive(mocks):
    timer, probes, _, children = mocks
    children.return_value = False
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)
    assert_rescheduled_once(timer)


@patch("position_processor.threading.Timer")
@patch("position_processor.logger")
def test_debug_printer_reschedules_even_if_logging_raises(logger, timer):
    logger.debug.side_effect = RuntimeError("boom")
    with pytest.raises(RuntimeError):
        position_processor.print_messages_debug()
    timer.assert_called_once_with(position_processor.DEBUG_INTERVAL, position_processor.print_messages_debug)
    timer.return_value.start.assert_called_once_with()
