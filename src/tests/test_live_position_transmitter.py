import datetime
from unittest.mock import MagicMock, patch

import pytest
from django.db import OperationalError

import live_position_transmitter as lpt
from position_processor_process import PERSON_TYPE


def _item(name="p1", is_simulator=False):
    now = datetime.datetime.now(datetime.timezone.utc)
    position = {"latitude": 1, "longitude": 2, "altitude": 3, "speed": 4, "course": 5}
    return (PERSON_TYPE, name, position, now, is_simulator)


class FakeQueue:
    def __init__(self, items):
        self.items = list(items)

    def get(self):
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _person(registration="LN-ABC"):
    return MagicMock(app_aircraft_registration=registration)


def _run(items, facade, person_get):
    queue = FakeQueue([*items, None])
    with (
        patch.object(lpt, "WebsocketFacade", return_value=facade),
        patch.object(lpt.Person.objects, "get", side_effect=person_get),
        patch.object(lpt, "close_old_connections") as close_old,
        patch.object(lpt, "connections") as conns,
        patch.object(lpt.django.db, "connections"),
        patch.object(lpt.time, "sleep") as sleep,
    ):
        lpt.live_position_transmitter_process(queue)
    return close_old, conns, sleep


def test_healthy_position_is_sent_and_simulator_position_is_not():
    facade = MagicMock()
    _run([_item(), _item(is_simulator=True)], facade, lambda **kw: _person())
    assert facade.transmit_airsports_position_data.call_count == 1
    assert facade.transmit_airsports_position_data.call_args.args[0] == "LN-ABC"


def test_unexpected_errors_skip_one_position_and_the_next_is_still_sent():
    facade = MagicMock()
    facade.transmit_airsports_position_data.side_effect = [RuntimeError("send failed"), None]
    outcomes = [ValueError("lookup broke"), _person(), _person(), _person()]

    def get(**kw):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    # lookup error, then send error, then success (names differ so the cache does not hide the lookups)
    _run([_item("a"), _item("b"), _item("c")], facade, get)
    assert facade.transmit_airsports_position_data.call_count == 2


def test_queue_failure_does_not_end_the_loop():
    facade = MagicMock()
    _run([OSError("queue broke"), _item()], facade, lambda **kw: _person())
    assert facade.transmit_airsports_position_data.call_count == 1


def test_database_error_closes_connections_and_next_lookup_works():
    facade = MagicMock()
    outcomes = [OperationalError(2006, "Server has gone away"), _person()]

    def get(**kw):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    _, conns, _ = _run([_item("a"), _item("b")], facade, get)
    conns.close_all.assert_called_once()
    assert facade.transmit_airsports_position_data.call_count == 1


def test_connections_are_cleaned_before_a_cache_miss_but_not_per_position():
    facade = MagicMock()
    close_old, _, _ = _run([_item("a")] * 5, facade, lambda **kw: _person())
    close_old.assert_called_once()  # one miss, four cache hits
    assert facade.transmit_airsports_position_data.call_count == 5


def test_repeated_failures_back_off_and_log_one_error():
    facade = MagicMock()
    failures = lpt.FAILURE_ERROR_THRESHOLD + 3
    with patch.object(lpt, "logger") as logger:
        _, _, sleep = _run([_item(str(i)) for i in range(failures)], facade, RuntimeError("down"))
    logger.exception.assert_called_once()
    assert sleep.call_count == failures
    delays = [c.args[0] for c in sleep.call_args_list]
    assert delays == sorted(delays)
    assert max(delays) <= lpt.MAX_BACKOFF_SECONDS
    facade.transmit_airsports_position_data.assert_not_called()


def test_success_resets_failure_count_so_a_new_outage_escalates_again():
    facade = MagicMock()
    errors = [RuntimeError("x")] * lpt.FAILURE_ERROR_THRESHOLD
    items = [_item(str(i)) for i in range(lpt.FAILURE_ERROR_THRESHOLD)] + [_item("ok")]
    items += [_item(f"n{i}") for i in range(lpt.FAILURE_ERROR_THRESHOLD)]
    outcomes = errors + [_person()] + errors

    def get(**kw):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with patch.object(lpt, "logger") as logger:
        _run(items, facade, get)
    assert logger.exception.call_count == 2


def test_stop_sentinel_and_keyboard_interrupt_still_stop():
    facade = MagicMock()
    _run([], facade, lambda **kw: _person())  # only the sentinel: returns
    with pytest.raises(KeyboardInterrupt):
        _run([KeyboardInterrupt()], facade, lambda **kw: _person())
