import logging
import multiprocessing
import time
from unittest.mock import MagicMock, patch

import pytest

import child_supervision as cs
import position_processor


def fake(alive, exitcode=None, pid=123):
    p = MagicMock()
    p.pid = pid
    p.is_alive.return_value = alive
    p.exitcode = exitcode
    return p


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    cs._reported.clear()
    cs.children.clear()
    monkeypatch.delenv(cs.RESTART_ENV, raising=False)
    yield
    cs._reported.clear()
    cs.children.clear()


def test_dead_children_reports_name_and_exit_code():
    assert cs.dead_children({"a": fake(False, 1), "b": fake(True)}) == [("a", 1)]


def test_live_children_change_nothing(caplog):
    assert cs.dead_children({"a": fake(True)}) == []
    assert cs.children_healthy({"a": fake(True)})
    assert not caplog.records


def test_unstarted_child_is_ignored():
    assert cs.dead_children({"a": fake(False, None, pid=None)}) == []


def test_dead_child_logged_once_and_stays_unhealthy(caplog):
    procs = {"transmitter": fake(False, -9)}
    with caplog.at_level(logging.WARNING, logger="child_supervision"):
        assert not cs.children_healthy(procs)
        assert not cs.children_healthy(procs)
        assert not cs.children_healthy(procs)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "transmitter" in errors[0].getMessage() and "-9" in errors[0].getMessage()


def test_switch_off_only_warns(monkeypatch, caplog):
    monkeypatch.setenv(cs.RESTART_ENV, "0")
    with caplog.at_level(logging.WARNING, logger="child_supervision"):
        assert cs.children_healthy({"x": fake(False, 1)})
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


def test_real_process_exiting_nonzero_is_detected():
    p = multiprocessing.get_context("spawn").Process(target=exit, args=(3,))
    p.start()
    p.join(30)
    assert cs.dead_children({"real": p}) == [("real", 3)]


@patch("position_processor.threading.Timer")
@patch("position_processor.probes")
@patch("position_processor.cache")
def test_check_connection_fails_liveness_when_child_dead(cache, probes, timer):
    cache.get.return_value = time.time()
    with patch.object(position_processor.child_supervision, "children_healthy", return_value=False):
        position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)


@patch("position_processor.threading.Timer")
@patch("position_processor.probes")
@patch("position_processor.cache")
def test_check_connection_alive_when_children_fine(cache, probes, timer):
    cache.get.return_value = time.time()
    position_processor.check_connection()
    probes.liveness.assert_called_once_with(True)


def test_disabled_scaler_exits_at_once_so_it_must_not_be_registered(monkeypatch):
    # position_processor's __main__ only starts (and so registers) the scaler when scaling_enabled(),
    # because a disabled scaler returns immediately, which would look like a death.
    import calculator_pool_scaler as s

    monkeypatch.setattr(s, "scaling_enabled", lambda: False)
    assert s.run_forever() is None
    assert "calculator_pool_scaler" not in cs.children
    assert cs.children_healthy()


@patch("position_processor.threading.Timer")
@patch("position_processor.probes")
@patch("position_processor.cache")
def test_dead_child_is_logged_once_even_when_heartbeat_is_stale(cache, probes, timer, caplog):
    cache.get.return_value = time.time() - 1000  # stale heartbeat
    cs.children["initial_processor"] = fake(False, 1)
    with caplog.at_level(logging.ERROR):
        position_processor.check_connection()
        position_processor.check_connection()
    assert [c.args for c in probes.liveness.call_args_list] == [(False,), (False,)]
    deaths = [r for r in caplog.records if "initial_processor" in r.getMessage()]
    assert len(deaths) == 1


@patch("position_processor.threading.Timer")
@patch("position_processor.probes")
@patch("position_processor.cache")
def test_stale_heartbeat_alone_behaves_as_before(cache, probes, timer, caplog):
    cache.get.return_value = time.time() - 1000
    with caplog.at_level(logging.ERROR):
        position_processor.check_connection()
    probes.liveness.assert_called_once_with(False)
    assert not [r for r in caplog.records if "has died" in r.getMessage()]
