import datetime
from unittest.mock import MagicMock, patch

import pytest
from django.core.exceptions import ObjectDoesNotExist
from django.db import OperationalError

import live_position_transmitter as lpt
from position_processor_process import CONTESTANT_TYPE, PERSON_TYPE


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


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _person(registration="LN-ABC"):
    return MagicMock(app_aircraft_registration=registration)


@pytest.fixture
def env():
    """Patches everything outside the module; yields a driver with step(item) -> keep_running."""
    clock = Clock()
    facade = MagicMock()
    with (
        patch.object(lpt, "_now", clock),
        patch.object(lpt, "WebsocketFacade", return_value=facade),
        patch.object(lpt.Person.objects, "get") as person_get,
        patch.object(lpt, "close_old_connections") as close_old,
        patch.object(lpt, "connections") as conns,
        patch.object(lpt.django.db, "connections"),
        patch.object(lpt.time, "sleep") as sleep,
        patch.object(lpt, "logger") as logger,
    ):
        person_get.return_value = _person()
        transmitter = lpt._Transmitter(facade)

        class Driver:
            pass

        d = Driver()
        d.clock, d.facade, d.person_get, d.close_old, d.conns, d.sleep, d.logger = (
            clock,
            facade,
            person_get,
            close_old,
            conns,
            sleep,
            logger,
        )
        d.transmitter = transmitter
        d.step = lambda item: lpt._run_step(FakeQueue([item]), transmitter)
        yield d


def test_healthy_position_is_sent_and_simulator_position_is_not(env):
    env.step(_item())
    env.step(_item(is_simulator=True))
    assert env.facade.transmit_airsports_position_data.call_count == 1
    assert env.facade.transmit_airsports_position_data.call_args.args[0] == "LN-ABC"


def test_unexpected_errors_skip_one_position_and_never_sleep(env):
    env.person_get.side_effect = [ValueError("lookup broke"), _person(), _person()]
    env.facade.transmit_airsports_position_data.side_effect = [RuntimeError("send failed"), None]
    for name in ("a", "b", "c"):
        assert env.step(_item(name)) is True
    assert env.facade.transmit_airsports_position_data.call_count == 2
    env.sleep.assert_not_called()


def test_queue_failure_does_not_end_the_loop(env):
    assert env.step(OSError("queue broke")) is True
    assert env.step(_item()) is True
    assert env.facade.transmit_airsports_position_data.call_count == 1


def test_database_error_closes_connections_and_next_lookup_works(env):
    env.person_get.side_effect = [OperationalError(2006, "Server has gone away"), _person()]
    env.step(_item("a"))
    env.conns.close_all.assert_called_once()
    env.step(_item("b"))
    assert env.facade.transmit_airsports_position_data.call_count == 1


def test_connections_are_cleaned_on_a_miss_at_most_every_interval_not_per_position(env):
    for _ in range(5):
        env.step(_item("a"))
    env.close_old.assert_called_once()  # one miss, four cache hits
    env.clock.t += lpt.DB_CLEANUP_INTERVAL_SECONDS + 1
    env.step(_item("b"))
    assert env.close_old.call_count == 2


def test_failed_lookup_is_remembered_briefly_so_an_outage_costs_one_attempt_per_window(env):
    env.person_get.side_effect = OperationalError(2006, "Server has gone away")
    for _ in range(50):
        env.step(_item("a"))
    assert env.person_get.call_count == 1
    env.clock.t += lpt.DB_FAILURE_MEMORY_SECONDS + 0.1
    env.step(_item("a"))
    assert env.person_get.call_count == 2
    env.facade.transmit_airsports_position_data.assert_not_called()


def test_unknown_person_is_still_looked_up_on_every_position(env):
    env.person_get.side_effect = ObjectDoesNotExist()
    for _ in range(3):
        env.step(_item("ghost"))
    assert env.person_get.call_count == 3
    env.facade.transmit_airsports_position_data.assert_not_called()
    env.logger.warning.assert_not_called()


def test_failures_are_logged_by_time_not_by_position_and_never_sleep(env):
    env.person_get.side_effect = OperationalError(2006, "Server has gone away")
    # many failures within one second: one warning
    for i in range(200):
        env.step(_item(f"k{i}"))
    assert env.logger.warning.call_count == 1
    env.logger.error.assert_not_called()
    env.logger.exception.assert_not_called()

    # after the warning interval: one summary warning
    env.clock.t += lpt.OUTAGE_WARNING_INTERVAL_SECONDS + 1
    for i in range(200):
        env.step(_item(f"m{i}"))
    assert env.logger.warning.call_count == 2
    assert "positions skipped" in env.logger.warning.call_args.args[0]

    # after the error threshold: exactly one error, however long it continues
    env.clock.t += lpt.OUTAGE_ERROR_AFTER_SECONDS
    for i in range(200):
        env.step(_item(f"n{i}"))
    assert env.logger.error.call_count == 1
    env.clock.t += 1
    env.step(_item("another"))
    assert env.logger.error.call_count == 1
    env.sleep.assert_not_called()


def test_recovery_logs_one_info_line_and_a_new_outage_starts_afresh(env):
    env.person_get.side_effect = [OperationalError(2006, "gone")] * 3
    for i in range(3):
        env.step(_item(f"k{i}"))
    env.logger.info.reset_mock()

    # a cache-less success right after the failure is not yet recovery
    env.person_get.side_effect = None
    env.person_get.return_value = _person()
    env.step(_item("fresh"))
    assert not [c for c in env.logger.info.call_args_list if "recovered" in c.args[0]]

    env.clock.t += lpt.DB_FAILURE_MEMORY_SECONDS + 1
    env.step(_item("fresh"))
    recovered = [c for c in env.logger.info.call_args_list if "recovered" in c.args[0]]
    assert len(recovered) == 1
    assert "3 positions skipped" in recovered[0].args[0]

    env.person_get.side_effect = OperationalError(2006, "gone")
    env.logger.warning.reset_mock()
    env.step(_item("again"))
    assert env.logger.warning.call_count == 1


def _contestant_item(contestant_id=7, is_simulator=False):
    return (CONTESTANT_TYPE, contestant_id, _item()[2], _item()[3], is_simulator)


def _contestant(registration="LN-XYZ", public=True, navigation_task_id=42):
    contestant = MagicMock(navigation_task_id=navigation_task_id)
    contestant.team.aeroplane.registration = registration
    contestant.navigation_task.everything_public = public
    return contestant


@pytest.fixture
def contestant_first(env):
    """Replaces the contestant query chain; yields the mock whose .first() decides the lookup result."""
    with patch.object(lpt.Contestant.objects, "filter") as filter_:
        first = filter_.return_value.select_related.return_value.first
        first.return_value = _contestant()
        env.first = first
        yield env


def test_contestant_position_uses_the_team_aeroplane_registration_and_public_task_id(contestant_first):
    env = contestant_first
    env.step(_contestant_item())
    env.facade.transmit_airsports_position_data.assert_called_once()
    args = env.facade.transmit_airsports_position_data.call_args.args
    assert args[0] == "LN-XYZ"
    assert args[3] == 42


def test_contestant_in_a_non_public_task_is_sent_without_navigation_task_id(contestant_first):
    env = contestant_first
    env.first.return_value = _contestant(public=False)
    env.step(_contestant_item())
    args = env.facade.transmit_airsports_position_data.call_args.args
    assert args[0] == "LN-XYZ"
    assert args[3] is None


def test_simulator_tracked_contestant_position_is_not_sent(contestant_first):
    env = contestant_first
    env.step(_contestant_item(is_simulator=True))
    env.facade.transmit_airsports_position_data.assert_not_called()


def test_missing_contestant_sends_nothing_and_is_cached(contestant_first):
    env = contestant_first
    env.first.return_value = None
    for _ in range(3):
        assert env.step(_contestant_item()) is True
    env.facade.transmit_airsports_position_data.assert_not_called()
    assert env.first.call_count == 1  # the miss is cached, as before
    env.logger.warning.assert_not_called()


def test_contestant_database_error_is_suppressed_per_key_then_retried_after_the_window(contestant_first):
    env = contestant_first
    env.first.side_effect = OperationalError(2006, "Server has gone away")
    for _ in range(20):
        env.step(_contestant_item(7))
    assert env.first.call_count == 1
    env.conns.close_all.assert_called()

    # The suppression is keyed separately from a person's, and from another contestant's.
    env.step(_item("a"))
    assert env.person_get.call_count == 1
    env.step(_contestant_item(8))
    assert env.first.call_count == 2

    env.first.side_effect = None
    env.first.return_value = _contestant()
    env.clock.t += lpt.DB_FAILURE_MEMORY_SECONDS + 0.1
    env.step(_contestant_item(7))
    assert env.first.call_count == 3
    # the person's position went out earlier, the contestant's only after the window
    names = [c.args[0] for c in env.facade.transmit_airsports_position_data.call_args_list]
    assert names == ["LN-ABC", "LN-XYZ"]


def test_person_with_the_same_id_does_not_share_a_suppression_key_with_a_contestant(contestant_first):
    env = contestant_first
    env.person_get.side_effect = OperationalError(2006, "gone")
    env.step(_item(7))
    env.step(_contestant_item(7))
    assert env.first.call_count == 1
    env.facade.transmit_airsports_position_data.assert_called_once()


def test_stop_sentinel_and_keyboard_interrupt_still_stop(env):
    assert env.step(None) is False
    with pytest.raises(KeyboardInterrupt):
        env.step(KeyboardInterrupt())
