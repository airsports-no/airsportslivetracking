"""
The live position queues have no TTL (so that the volatile-lru eviction policy never drops a queued position), so what
leaves one behind must remove it: the periodic sweep for live queues, and the recalculation code for its override queues,
also when the recalculation fails.
"""

import datetime
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, Contestant, Crew, NavigationTask, Person, Route, Team
from display.services.position_queue_cleanup import STALE_AFTER, sweep_stale_position_queues
from display.utilities.calculator_running_utilities import (
    DISPATCH_PENDING_KEY_BASE,
    calculator_dispatch_pending,
    calculator_is_alive,
    calculator_is_terminated,
)
from display.utilities.tracking_definitions import TrackingService
from redis_queue import DEFAULT_NAMESPACE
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


class SweepStalePositionQueuesTest(TestCase):
    def setUp(self):
        for target in ("display.models.contestant.get_traccar_instance", "display.signals.get_traccar_instance"):
            patcher = patch(target, return_value=TraccarMock)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = datetime.datetime.now(datetime.timezone.utc)
        start = self.now - datetime.timedelta(days=5)
        self.contest = Contest.objects.create(name="Cup", start_time=start, finish_time=self.now)
        self.task = NavigationTask.create(
            name="Task",
            original_scorecard=get_default_scorecard(),
            start_time=start,
            finish_time=self.now,
            route=Route.objects.create(name="Route"),
            contest=self.contest,
        )

    def make_contestant(self, number, finished_ago):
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
        self.addCleanup(calculator_is_terminated, contestant.pk)
        return contestant

    def queue(self, pk):
        return f"{DEFAULT_NAMESPACE}:{pk}"

    def test_deletes_only_the_queues_of_long_finished_and_deleted_contestants(self):
        long_finished = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        recently_finished = self.make_contestant(2, STALE_AFTER - datetime.timedelta(hours=1))
        deleted_pk = 987654321
        redis = FakeRedis(
            [
                self.queue(long_finished.pk),
                self.queue(recently_finished.pk),
                self.queue(deleted_pk),
                # A recalculation's queue: removed by the recalculation, never by the sweep
                f"{DEFAULT_NAMESPACE}:override_{long_finished.pk}",
            ]
        )

        self.assertEqual(sweep_stale_position_queues(redis, self.now), 2)

        self.assertEqual(
            redis.remaining(),
            sorted([self.queue(recently_finished.pk), f"{DEFAULT_NAMESPACE}:override_{long_finished.pk}"]),
        )

    def test_keeps_the_queue_of_a_running_or_dispatched_calculator(self):
        running = self.make_contestant(1, STALE_AFTER + datetime.timedelta(hours=1))
        dispatched = self.make_contestant(2, STALE_AFTER + datetime.timedelta(hours=1))
        calculator_is_alive(running.pk, 30)
        calculator_dispatch_pending(dispatched.pk, 30)
        self.addCleanup(cache.delete, f"{DISPATCH_PENDING_KEY_BASE}_{dispatched.pk}")
        redis = FakeRedis([self.queue(running.pk), self.queue(dispatched.pk)])

        self.assertEqual(sweep_stale_position_queues(redis, self.now), 0)

        self.assertEqual(redis.remaining(), sorted([self.queue(running.pk), self.queue(dispatched.pk)]))

    def test_nothing_to_sweep(self):
        self.assertEqual(sweep_stale_position_queues(FakeRedis([]), self.now), 0)

    def test_the_sweep_is_scheduled(self):
        self.assertEqual(
            settings.CELERY_BEAT_SCHEDULE["sweep_stale_position_queues"]["task"],
            "display.tasks.sweep_stale_position_queues",
        )


class RecalculationRemovesItsQueueTest(SimpleTestCase):
    @patch("playback_tools.playback.Contestant")
    @patch("playback_tools.playback.cancel_termination_request")
    @patch("playback_tools.playback.ContestantProcessor")
    @patch("playback_tools.playback.RedisQueue")
    def test_the_override_queue_is_removed_when_the_run_fails(self, queue_cls, processor_cls, _cancel, _contestant):
        from playback_tools.playback import recalculate_live_contestant

        queue = MagicMock()
        queue.empty.return_value = True
        queue_cls.return_value = queue
        processor_cls.return_value.run.side_effect = RuntimeError("calculator failed")
        contestant = MagicMock()
        contestant.finished_by_time = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
        contestant.tracking_service = TrackingService.TRACCAR
        contestant.get_traccar_track.return_value = [{"id": 1}]

        with self.assertRaises(RuntimeError):
            recalculate_live_contestant(contestant)

        queue.clear.assert_called_once_with()


class CacheEntriesExpireTest(SimpleTestCase):
    def test_no_cache_makes_every_entry_permanent(self):
        """volatile-lru only evicts keys with a TTL: a cache whose default timeout is None could never be evicted."""
        for name, config in settings.CACHES.items():
            self.assertIsNotNone(config.get("TIMEOUT", 300), name)
