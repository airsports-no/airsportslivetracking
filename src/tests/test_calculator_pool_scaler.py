import threading
from unittest.mock import MagicMock, patch

import pytest
import redis
from django.db import OperationalError, connections

import calculator_pool_scaler
from calculator_pool_scaler import _reconcile_once, desired_replicas, wake_pool_if_cold
from display.utilities.calculator_running_utilities import calculator_is_alive, calculator_is_terminated
from live_tracking_map import settings


class TestDesiredReplicas:
    """
    desired_replicas() is the pure sizing function driving
    src/calculator_pool_scaler.py, which replaced the KEDA ScaledObject that
    used to autoscale the live-calculator pool. Its one hard invariant: the
    result must only ever be 0 when scheduled, running and queued are all 0 -
    a shrink can never evict a pod that is actually holding a live
    contestant, even if the schedule query (scheduled) momentarily disagrees
    with the broker/heartbeat signals (running, queued).
    """

    def test_all_zero_scales_to_zero(self):
        assert desired_replicas(scheduled=0, running=0, queued=0, slots=12, maximum=4) == 0

    def test_single_contestant_needs_one_pod(self):
        assert desired_replicas(scheduled=1, running=0, queued=0, slots=12, maximum=4) == 1

    def test_exact_multiple_of_slots(self):
        assert desired_replicas(scheduled=12, running=0, queued=0, slots=12, maximum=4) == 1

    def test_one_over_a_multiple_of_slots_rounds_up(self):
        assert desired_replicas(scheduled=13, running=0, queued=0, slots=12, maximum=4) == 2

    def test_running_plus_queued_floor_can_exceed_scheduled(self):
        # The schedule query can lag reality (DB replication, a
        # finished_by_time extension) - running+queued is the independent
        # floor that protects against scaling down out from under live work.
        assert desired_replicas(scheduled=0, running=5, queued=8, slots=12, maximum=4) == 2

    def test_scheduled_can_exceed_running_plus_queued(self):
        # The common case: contestants are scheduled (prewarm window open)
        # but none has actually started yet.
        assert desired_replicas(scheduled=20, running=0, queued=0, slots=12, maximum=4) == 2

    def test_demand_above_max_replicas_is_clamped(self):
        assert desired_replicas(scheduled=100, running=0, queued=0, slots=12, maximum=4) == 4

    def test_any_nonzero_signal_alone_prevents_scaling_to_zero(self):
        assert desired_replicas(scheduled=0, running=1, queued=0, slots=12, maximum=4) == 1
        assert desired_replicas(scheduled=0, running=0, queued=1, slots=12, maximum=4) == 1

    def test_nonpositive_slots_is_rejected(self):
        with pytest.raises(ValueError):
            desired_replicas(scheduled=1, running=0, queued=0, slots=0, maximum=4)


class TestWakePoolIfCold:
    """
    wake_pool_if_cold() is the eager counterpart to desired_replicas()/
    run_forever()'s periodic reconcile: called synchronously from
    add_positions_to_calculator (position_processor_process.py) the instant a
    brand-new calculator task is dispatched, so a contestant with an
    immediate tracker_start_time (no lead time for the periodic scaler to
    have already prewarmed the pool) doesn't sit queued for up to
    CALCULATOR_POOL_POLL_SECONDS before anything reacts.
    """

    def setup_method(self):
        # _apps_api is a process-local lazy-init cache shared with
        # run_forever() - reset it so tests don't leak state into each other
        # or depend on run order.
        calculator_pool_scaler._apps_api = None

    @patch("calculator_pool_scaler.scaling_enabled", return_value=False)
    @patch("calculator_pool_scaler._build_apps_api")
    def test_does_nothing_when_scaling_disabled(self, mock_build_api, mock_enabled):
        wake_pool_if_cold()
        mock_build_api.assert_not_called()

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._patch_replicas")
    @patch("calculator_pool_scaler._current_replicas", return_value=0)
    @patch("calculator_pool_scaler._build_apps_api")
    def test_wakes_pool_when_at_zero(self, mock_build_api, mock_current, mock_patch, mock_enabled):
        wake_pool_if_cold()
        mock_patch.assert_called_once()
        assert mock_patch.call_args.args[-1] == 1

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._patch_replicas")
    @patch("calculator_pool_scaler._current_replicas", return_value=3)
    @patch("calculator_pool_scaler._build_apps_api")
    def test_does_not_patch_when_already_warm(self, mock_build_api, mock_current, mock_patch, mock_enabled):
        # A warm pool is run_forever()'s job to size correctly - the eager
        # nudge only ever unsticks from zero, never second-guesses a
        # positive replica count.
        wake_pool_if_cold()
        mock_patch.assert_not_called()

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api", side_effect=RuntimeError("kubernetes API unreachable"))
    def test_kubernetes_failure_is_swallowed(self, mock_build_api, mock_enabled):
        # Must never raise - this runs inline in the position-ingest hot path
        # (add_positions_to_calculator), and a transient Kubernetes API error
        # must not break position ingestion. The periodic scaler still
        # catches this contestant on its next poll.
        wake_pool_if_cold()


class TestRunForeverStartup:
    """
    run_forever() is spawned as a daemon process with no restart supervision
    (see the Process(...) call in position_processor.py), so an unhandled
    exception during its one-time Kubernetes/Redis client setup would kill
    schedule-aware scaling for the rest of the pod's life - potentially
    days - with nothing else noticing. It must retry instead of propagating.
    """

    def setup_method(self):
        calculator_pool_scaler._apps_api = None

    @pytest.fixture(autouse=True)
    def _no_real_database_cleanup(self):
        # These tests have no database access; the loop's real connection clean-up would raise (and log a
        # warning) whenever an earlier test left a connection open, making the warning counts order-dependent.
        with patch("calculator_pool_scaler.close_old_connections"), patch("calculator_pool_scaler.connections"):
            yield

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api")
    @patch("calculator_pool_scaler.redis.Redis")
    @patch("calculator_pool_scaler._reconcile_once")
    @patch("calculator_pool_scaler.time.sleep")
    def test_retries_initial_setup_failure_instead_of_crashing(
        self, mock_sleep, mock_reconcile, mock_redis, mock_build_api, mock_enabled
    ):
        class StopLoop(Exception):
            pass

        mock_build_api.side_effect = [RuntimeError("kubernetes API unreachable"), object()]
        mock_sleep.side_effect = [None, StopLoop]

        with pytest.raises(StopLoop):
            calculator_pool_scaler.run_forever()

        assert mock_build_api.call_count == 2
        mock_reconcile.assert_called_once()

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api", return_value=object())
    @patch("calculator_pool_scaler.redis.Redis")
    @patch("calculator_pool_scaler._reconcile_once")
    @patch("calculator_pool_scaler.time.sleep")
    @patch("calculator_pool_scaler.logger")
    def test_transient_reconcile_failures_warn_before_escalating_to_error(
        self, mock_logger, mock_sleep, mock_reconcile, mock_redis, mock_build_api, mock_enabled
    ):
        # Regression test for PYTHON-DJANGO-2P: a single transient GKE API ConnectionRefusedError
        # during the 60s poll loop should log a warning, and only escalate to logger.exception
        # after RECONCILE_FAILURE_ERROR_THRESHOLD consecutive failures (resetting after success).
        class StopLoop(Exception):
            pass

        mock_reconcile.side_effect = [
            RuntimeError("transient 1"),
            None,  # resets consecutive_failures to 0
            RuntimeError("fail 1"),
            RuntimeError("fail 2"),
            RuntimeError("fail 3"),
        ]
        mock_sleep.side_effect = [None, None, None, None, StopLoop]

        with pytest.raises(StopLoop):
            calculator_pool_scaler.run_forever()

        assert mock_logger.warning.call_count == 3
        mock_logger.exception.assert_called_once()


class TestReconcileOnceIndependentFloor:
    """
    Regression test for the "independent floor" finding: _reconcile_once must not shrink the
    pool out from under a calculator that's still genuinely running, even when the schedule query
    no longer includes its contestant (e.g. it's draining its position queue past
    finished_by_time, or should_i_terminate() advanced finished_by_time to an inferred landing
    time). count_running(scheduled_pks) could never catch this, since it can only report a subset
    of whatever pks the schedule query itself just produced.
    """

    PK = 90_000_101

    def setup_method(self):
        calculator_is_terminated(self.PK)

    def teardown_method(self):
        calculator_is_terminated(self.PK)

    @patch("calculator_pool_scaler._current_replicas", return_value=0)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=[])
    def test_a_calculator_missing_from_the_schedule_query_still_holds_the_pool_open(
        self, mock_scheduled, mock_current
    ):
        calculator_is_alive(self.PK, 30)

        cache_redis_connection = redis.Redis.from_url(settings.REDIS_CACHE_URL)
        mock_apps_api = MagicMock()
        mock_broker_redis = MagicMock()
        mock_broker_redis.llen.return_value = 0

        with patch("calculator_pool_scaler._patch_replicas") as mock_patch:
            _reconcile_once(
                mock_apps_api,
                mock_broker_redis,
                cache_redis_connection,
                {
                    "deployment": "live-calculator",
                    "namespace": "default",
                    "slots_per_pod": 12,
                    "max_replicas": 4,
                    "prewarm_minutes": 15,
                },
            )

        # scheduled=0 and queued=0, but the still-running calculator must have kept the
        # target above zero - a bare count_running(scheduled_pks=[]) would always be 0 here.
        mock_patch.assert_called_once()
        assert mock_patch.call_args.args[-1] >= 1

    CONFIG = {
        "deployment": "live-calculator",
        "namespace": "default",
        "slots_per_pod": 12,
        "max_replicas": 4,
        "prewarm_minutes": 15,
    }

    def _reconcile(self, queued=0):
        mock_broker_redis = MagicMock()
        mock_broker_redis.llen.return_value = queued
        with patch("calculator_pool_scaler._patch_replicas") as mock_patch:
            _reconcile_once(MagicMock(), mock_broker_redis, redis.Redis.from_url(settings.REDIS_CACHE_URL), self.CONFIG)
        return mock_patch

    @patch("calculator_pool_scaler._current_replicas", return_value=2)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=[])
    def test_does_not_shrink_under_running_calculators(self, mock_scheduled, mock_current):
        # A shrink would remove a pod Kubernetes picks, killing (and restarting elsewhere) its calculators.
        calculator_is_alive(self.PK, 30)
        self._reconcile().assert_not_called()

    @patch("calculator_pool_scaler._current_replicas", return_value=1)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=list(range(13)))
    def test_still_grows_under_running_calculators(self, mock_scheduled, mock_current):
        calculator_is_alive(self.PK, 30)
        mock_patch = self._reconcile()
        mock_patch.assert_called_once()
        assert mock_patch.call_args.args[-1] == 2

    # Not the real heartbeat count: a heartbeat left by another test (or a dev calculator) must not hold the pool.
    @patch("calculator_pool_scaler.count_all_running", return_value=0)
    @patch("calculator_pool_scaler._current_replicas", return_value=2)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=[])
    def test_shrinks_once_nothing_runs(self, mock_scheduled, mock_current, mock_running):
        mock_patch = self._reconcile()
        mock_patch.assert_called_once()
        assert mock_patch.call_args.args[-1] == 0


class TestRunForeverDatabaseConnections:
    """
    PYTHON-DJANGO-5: the loop runs outside the request cycle, so Django never closed a dropped database
    connection for it and every poll failed on the same dead connection until the pod restarted.
    """

    class StopLoop(Exception):
        pass

    def _run(self, iterations):
        # time.sleep runs once per iteration; the Nth call ends the loop.
        with patch("calculator_pool_scaler.time.sleep", side_effect=[None] * (iterations - 1) + [self.StopLoop]):
            with pytest.raises(self.StopLoop):
                calculator_pool_scaler.run_forever()

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api", return_value=object())
    @patch("calculator_pool_scaler.redis.Redis")
    @patch("calculator_pool_scaler._reconcile_once")
    @patch("calculator_pool_scaler.connections")
    @patch("calculator_pool_scaler.close_old_connections")
    def test_old_connections_are_closed_before_every_reconcile(
        self, mock_close_old, mock_connections, mock_reconcile, mock_redis, mock_build_api, mock_enabled
    ):
        calls = []
        mock_close_old.side_effect = lambda: calls.append("close_old")
        mock_reconcile.side_effect = lambda *a, **k: calls.append("reconcile")

        self._run(3)

        assert calls == ["close_old", "reconcile"] * 3
        mock_connections.close_all.assert_not_called()

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api", return_value=object())
    @patch("calculator_pool_scaler.redis.Redis")
    @patch("calculator_pool_scaler._reconcile_once")
    @patch("calculator_pool_scaler.connections")
    @patch("calculator_pool_scaler.close_old_connections")
    @patch("calculator_pool_scaler.logger")
    def test_dropped_connection_costs_one_warned_poll_and_the_next_one_succeeds(
        self, mock_logger, mock_close_old, mock_connections, mock_reconcile, mock_redis, mock_build_api, mock_enabled
    ):
        calls = []
        mock_close_old.side_effect = lambda: calls.append("close_old")
        mock_connections.close_all.side_effect = lambda: calls.append("close_all")
        outcomes = [OperationalError(2006, "Server has gone away"), None, None]

        def reconcile(*args, **kwargs):
            calls.append("reconcile")
            outcome = outcomes.pop(0)
            if outcome is not None:
                raise outcome

        mock_reconcile.side_effect = reconcile

        self._run(3)

        assert calls == ["close_old", "reconcile", "close_all", "close_old", "reconcile", "close_old", "reconcile"]
        # One failed poll is below RECONCILE_FAILURE_ERROR_THRESHOLD: a warning, no error/Sentry event.
        assert mock_logger.warning.call_count == 1
        mock_logger.exception.assert_not_called()
        mock_logger.error.assert_not_called()

    @patch("calculator_pool_scaler.connections")
    @patch("calculator_pool_scaler.close_old_connections")
    @patch("calculator_pool_scaler._reconcile_once", side_effect=OperationalError(2006, "Server has gone away"))
    def test_iteration_never_raises_even_if_connection_cleanup_itself_fails(
        self, mock_reconcile, mock_close_old, mock_connections
    ):
        mock_close_old.side_effect = RuntimeError("cleanup broke")
        mock_connections.close_all.side_effect = RuntimeError("close broke")

        failures = calculator_pool_scaler._run_iteration(None, None, None, {}, 0)

        assert failures == 1
        mock_connections.close_all.assert_called_once()


@pytest.mark.django_db
class TestRunIterationRecoversFromARealDeadConnection:
    """
    Unlike TestRunForeverDatabaseConnections, nothing about the database is mocked here: the DB-API connection
    behind Django's wrapper is really closed (as a MySQL restart or idle timeout does), and the real
    close_old_connections / connections.close_all and the real ORM query in _scheduled_contestant_pks are used.
    Only Kubernetes and Redis are replaced.

    The scenario runs in a worker thread, whose Django connection is its own (connections are thread-local) and
    sits outside the test's wrapping transaction. That keeps this a plain (rolled-back) test instead of a
    TransactionTestCase: a TransactionTestCase truncates every table afterwards, including the rows data
    migrations created, and serialized_rollback only restores them at the start of the next serialized test.
    """

    CONFIG = {
        "deployment": "live-calculator",
        "namespace": "default",
        "slots_per_pod": 12,
        "max_replicas": 4,
        "prewarm_minutes": 15,
    }

    def _in_thread(self, scenario):
        outcome = {}

        def target():
            try:
                connections["default"].ensure_connection()
                with (
                    patch("calculator_pool_scaler.count_all_running", return_value=0),
                    patch("calculator_pool_scaler._queued_count", return_value=0),
                    patch("calculator_pool_scaler._current_replicas", return_value=0),
                    patch("calculator_pool_scaler._patch_replicas"),
                ):
                    outcome["result"] = scenario()
            except BaseException as exc:  # reported in the main thread
                outcome["error"] = exc
            finally:
                try:
                    connections.close_all()
                except Exception:
                    pass
                connections["default"].connection = None

        thread = threading.Thread(target=target)
        thread.start()
        thread.join()
        if "error" in outcome:
            raise outcome["error"]
        return outcome["result"]

    @staticmethod
    def _kill_connection():
        """Close the socket behind Django's back; the wrapper still believes it is open."""
        dead = connections["default"].connection
        dead.close()
        return dead

    def _iterate(self, failures=0):
        return calculator_pool_scaler._run_iteration(object(), object(), object(), self.CONFIG, failures)

    def test_real_cleanup_replaces_the_dead_connection_and_the_poll_succeeds(self):
        def scenario():
            dead = self._kill_connection()
            with pytest.raises(Exception):
                calculator_pool_scaler._scheduled_contestant_pks(15)  # the connection really is dead
            failures = self._iterate()
            return failures, connections["default"].connection is not None, connections["default"].connection is dead

        failures, has_connection, is_same = self._in_thread(scenario)
        assert failures == 0  # the health check in close_old_connections discards it: no failed poll at all
        assert has_connection
        assert not is_same

    def test_a_failed_poll_closes_the_connection_so_the_next_poll_succeeds(self):
        # Even when close_old_connections does not notice (a no-op here), the failure path alone recovers.
        def scenario():
            dead = self._kill_connection()
            with patch("calculator_pool_scaler.close_old_connections"):
                first = self._iterate()
                second = self._iterate(first)
            return first, second, connections["default"].connection is dead

        first, second, is_same = self._in_thread(scenario)
        assert first == 1
        assert second == 0
        assert not is_same

    def test_without_the_cleanup_the_same_sequence_keeps_failing(self):
        def scenario():
            self._kill_connection()
            failures = 0
            with (
                patch("calculator_pool_scaler.close_old_connections"),
                patch.object(calculator_pool_scaler.connections, "close_all"),
            ):
                for _ in range(4):
                    failures = self._iterate(failures)
            return failures

        assert self._in_thread(scenario) == 4  # the bug: every poll fails on the same dead connection


class TestStartupShrinkGrace:
    """
    Right after the scaler starts it may grow the pool but not shrink it: a running count read before the calculators'
    heartbeats are back (the processor used to clear the whole cache on every start) must not shrink the pool under them.
    """

    CONFIG = TestReconcileOnceIndependentFloor.CONFIG

    def _reconcile(self, shrink_allowed):
        mock_broker_redis = MagicMock()
        mock_broker_redis.llen.return_value = 0
        with patch("calculator_pool_scaler._patch_replicas") as mock_patch:
            _reconcile_once(MagicMock(), mock_broker_redis, MagicMock(), self.CONFIG, shrink_allowed=shrink_allowed)
        return mock_patch

    @patch("calculator_pool_scaler.count_all_running", return_value=0)
    @patch("calculator_pool_scaler._current_replicas", return_value=2)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=[])
    def test_does_not_shrink_during_the_grace(self, mock_scheduled, mock_current, mock_running):
        self._reconcile(shrink_allowed=False).assert_not_called()

    @patch("calculator_pool_scaler.count_all_running", return_value=0)
    @patch("calculator_pool_scaler._current_replicas", return_value=1)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=list(range(13)))
    def test_still_grows_during_the_grace(self, mock_scheduled, mock_current, mock_running):
        mock_patch = self._reconcile(shrink_allowed=False)
        mock_patch.assert_called_once()
        assert mock_patch.call_args.args[-1] == 2

    @patch("calculator_pool_scaler.scaling_enabled", return_value=True)
    @patch("calculator_pool_scaler._build_apps_api", return_value=object())
    @patch("calculator_pool_scaler.redis.Redis")
    @patch("calculator_pool_scaler._reconcile_once")
    @patch("calculator_pool_scaler.close_old_connections")
    @patch("calculator_pool_scaler.time.sleep")
    @patch("calculator_pool_scaler.time.monotonic")
    def test_run_forever_allows_shrinking_only_after_the_grace(
        self, mock_monotonic, mock_sleep, mock_close_old, mock_reconcile, mock_redis, mock_build_api, mock_enabled
    ):
        class StopLoop(Exception):
            pass

        grace = calculator_pool_scaler.STARTUP_SHRINK_GRACE_SECONDS
        # Start, then the moments of three polls: right away, just inside the grace, and after it.
        mock_monotonic.side_effect = [1000.0, 1000.0, 1000.0 + grace - 1, 1000.0 + grace]
        mock_sleep.side_effect = [None, None, StopLoop]

        with pytest.raises(StopLoop):
            calculator_pool_scaler.run_forever()

        assert [c.kwargs["shrink_allowed"] for c in mock_reconcile.call_args_list] == [False, False, True]
