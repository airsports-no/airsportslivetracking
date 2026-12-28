"""
The live position queues have no TTL (so that the volatile-lru eviction policy never drops a queued position), so what
leaves one behind must remove it: the periodic sweep for live queues, and each recalculation for its own queue, also when
the recalculation fails (and the TTL of that queue when even that never runs).
"""

import datetime
from unittest.mock import MagicMock, patch

import redis_lock
from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from redis import Redis

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, Contestant, ContestantTrack, Crew, NavigationTask, Person, Route, Team
from display.services.position_queue_cleanup import STALE_AFTER, sweep_stale_position_queues
from display.utilities.calculator_running_utilities import (
    DISPATCH_PENDING_KEY_BASE,
    calculator_dispatch_pending,
    calculator_is_alive,
    calculator_is_terminated,
)
from display.utilities.tracking_definitions import TrackingService
from redis_queue import DEFAULT_NAMESPACE, RedisQueue
from utilities.mock_utilities import TraccarMock


class FakeRedis:
    def __init__(self, keys):
        self.keys = {key.encode(): b"x" for key in keys}

    def scan_iter(self, match, count):
        prefix = match.rstrip("*").encode()
        return [key for key in list(self.keys) if key.startswith(prefix)]

    def delete(self, *keys):
        for key in keys:
            self.keys.pop(key, None)

    def remaining(self):
        return sorted(key.decode() for key in self.keys)


def lock_connection():
    """The dispatch locks live in the real Redis DB 2, as in production."""
    return Redis(settings.REDIS_HOST, settings.REDIS_PORT, 2, password=settings.REDIS_PASSWORD)


class SweepStalePositionQueuesTest(TestCase):
    def setUp(self):
        for target in ("display.models.contestant.get_traccar_instance", "display.signals.get_traccar_instance"):
            patcher = patch(target, return_value=TraccarMock)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = datetime.datetime.now(datetime.timezone.utc)
        start = self.now - datetime.timedelta(days=10)
        self.contest = Contest.objects.create(name="Cup", start_time=start, finish_time=self.now)
        self.task = NavigationTask.create(
            name="Task",
            original_scorecard=get_default_scorecard(),
            start_time=start,
            finish_time=self.now,
            route=Route.objects.create(name="Route"),
            contest=self.contest,
        )
        self.locks = lock_connection()

    def make_contestant(self, number, finished_ago, calculator_finished=False):
        person = Person.objects.create(first_name="Pi", last_name=f"Lot{number}", email=f"pilot{number}@example.com")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration=f"LN-{number}")
        )
        finished = self.now - finished_ago
        contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.task,
            contestant_number=number,
            tracker_start_time=finished - datetime.timedelta(hours=2),
            takeoff_time=finished - datetime.timedelta(hours=1),
            finished_by_time=finished,
        )
        ContestantTrack.objects.update_or_create(
            contestant=contestant, defaults={"calculator_finished": calculator_finished}
        )
        self.addCleanup(calculator_is_terminated, contestant.pk)
        self.addCleanup(cache.delete, f"{DISPATCH_PENDING_KEY_BASE}_{contestant.pk}")
        return contestant

    def queue(self, pk):
        return f"{DEFAULT_NAMESPACE}:{pk}"

    def sweep(self, redis):
        return sweep_stale_position_queues(redis, self.locks, self.now)

    def test_deletes_only_what_nothing_needs(self):
        long_over = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        calculated = self.make_contestant(2, datetime.timedelta(hours=1), calculator_finished=True)
        # Finished two days ago but never calculated (a dispatch held up through a worker outage): keep its input
        not_calculated = self.make_contestant(3, datetime.timedelta(days=2))
        deleted_pk = 987654321
        redis = FakeRedis(
            [
                self.queue(long_over.pk),
                self.queue(calculated.pk),
                self.queue(not_calculated.pk),
                self.queue(deleted_pk),
                # A recalculation's queue: removed by the recalculation (or its TTL), never by the sweep
                f"{DEFAULT_NAMESPACE}:override_{long_over.pk}_abc",
            ]
        )

        self.assertEqual(self.sweep(redis), 3)

        self.assertEqual(
            redis.remaining(),
            sorted([self.queue(not_calculated.pk), f"{DEFAULT_NAMESPACE}:override_{long_over.pk}_abc"]),
        )

    def test_keeps_the_queue_of_a_running_or_dispatched_calculator(self):
        running = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        dispatched = self.make_contestant(2, STALE_AFTER + datetime.timedelta(hours=1))
        calculator_is_alive(running.pk, 30)
        calculator_dispatch_pending(dispatched.pk, 30)
        redis = FakeRedis([self.queue(running.pk), self.queue(dispatched.pk)])

        self.assertEqual(self.sweep(redis), 0)

        self.assertEqual(redis.remaining(), sorted([self.queue(running.pk), self.queue(dispatched.pk)]))

    def test_a_dispatch_between_selection_and_delete_keeps_the_queue(self):
        contestant = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        redis = FakeRedis([self.queue(contestant.pk)])

        # Not pending when the queue is selected, pending when it is checked again under the dispatch lock
        with patch(
            "display.utilities.calculator_running_utilities.is_dispatch_pending", side_effect=[False, True]
        ) as pending:
            self.assertEqual(self.sweep(redis), 0)

        self.assertEqual(pending.call_count, 2)
        self.assertEqual(redis.remaining(), [self.queue(contestant.pk)])

    def test_a_queue_whose_dispatch_lock_is_held_is_left_for_the_next_sweep(self):
        contestant = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        redis = FakeRedis([self.queue(contestant.pk)])

        held = redis_lock.Lock(self.locks, f"calculator_dispatch_{contestant.pk}")
        self.assertTrue(held.acquire(blocking=False))
        self.addCleanup(held.release)

        self.assertEqual(self.sweep(redis), 0)

        self.assertEqual(redis.remaining(), [self.queue(contestant.pk)])

    def test_nothing_to_sweep(self):
        self.assertEqual(self.sweep(FakeRedis([])), 0)

    def test_the_sweep_is_scheduled(self):
        self.assertEqual(
            settings.CELERY_BEAT_SCHEDULE["sweep_stale_position_queues"]["task"],
            "display.tasks.sweep_stale_position_queues",
        )


class RecalculationQueueTest(SimpleTestCase):
    def run_failing_recalculation(self, queue_cls, processor_cls, fail_in):
        from playback_tools.playback import recalculate_live_contestant

        queue = MagicMock()
        queue_cls.return_value = queue
        if fail_in == "append":
            queue.append.side_effect = RuntimeError("OOM command not allowed")
        else:
            processor_cls.return_value.run.side_effect = RuntimeError("calculator failed")
        contestant = MagicMock()
        contestant.pk = 42
        contestant.finished_by_time = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
        contestant.tracking_service = TrackingService.TRACCAR
        contestant.get_traccar_track.return_value = [{"id": 1}]
        # No uploaded track (Django raises RelatedObjectDoesNotExist, an AttributeError), so the track is the tracker's
        del contestant.contestantuploadedtrack

        with self.assertRaises(RuntimeError):
            recalculate_live_contestant(contestant)
        return queue

    @patch("playback_tools.playback.Contestant")
    @patch("playback_tools.playback.cancel_termination_request")
    @patch("playback_tools.playback.ContestantProcessor")
    @patch("playback_tools.playback.RedisQueue")
    def test_the_queue_is_removed_when_the_run_fails(self, queue_cls, processor_cls, _cancel, _contestant):
        queue = self.run_failing_recalculation(queue_cls, processor_cls, "run")
        queue.clear.assert_called_once_with()

    @patch("playback_tools.playback.Contestant")
    @patch("playback_tools.playback.cancel_termination_request")
    @patch("playback_tools.playback.ContestantProcessor")
    @patch("playback_tools.playback.RedisQueue")
    def test_the_queue_is_removed_when_filling_it_fails(self, queue_cls, processor_cls, _cancel, _contestant):
        queue = self.run_failing_recalculation(queue_cls, processor_cls, "append")
        queue.clear.assert_called_once_with()
        processor_cls.assert_not_called()

    def test_each_run_has_its_own_queue_with_a_ttl(self):
        from playback_tools.playback import RECALCULATION_QUEUE_TTL_SECONDS, recalculation_queue

        first_name, first = recalculation_queue(42)
        second_name, second = recalculation_queue(42)
        self.assertNotEqual(first_name, second_name)
        self.assertTrue(first_name.startswith("override_42_"))
        self.assertEqual(first.queue_name, f"{DEFAULT_NAMESPACE}:{first_name}")
        self.assertEqual(first.ttl_seconds, RECALCULATION_QUEUE_TTL_SECONDS)


class RedisQueueTtlTest(SimpleTestCase):
    def test_append_sets_the_ttl_when_given(self):
        queue = RedisQueue("ttl_test", ttl_seconds=60)
        queue.redis_handle = MagicMock()
        pipeline = queue.redis_handle.pipeline.return_value

        queue.append({"id": 1})

        pipeline.rpush.assert_called_once()
        pipeline.expire.assert_called_once_with(queue.queue_name, 60)
        pipeline.execute.assert_called_once_with()

    def test_a_live_queue_has_no_ttl(self):
        queue = RedisQueue("ttl_test")
        queue.redis_handle = MagicMock()

        queue.append({"id": 1})

        queue.redis_handle.rpush.assert_called_once()
        queue.redis_handle.expire.assert_not_called()
        queue.redis_handle.pipeline.assert_not_called()


class CacheEntriesExpireTest(SimpleTestCase):
    def test_no_cache_makes_every_entry_permanent(self):
        """volatile-lru only evicts keys with a TTL: a cache whose default timeout is None could never be evicted."""
        for name, config in settings.CACHES.items():
            self.assertIsNotNone(config.get("TIMEOUT", 300), name)
