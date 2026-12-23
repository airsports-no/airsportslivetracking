"""
A termination request (terminate, reset, or one made before the calculator started) holds until something clears it
on purpose: restart and the recalculations. It used to be stored with the cache's default timeout (300 s), so a reset
contestant whose positions kept coming was scored again by a new calculator five minutes later.

Uses the real Redis-backed cache, since the lifetime is the Redis key's.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache, caches
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework.test import APITestCase

import position_processor_process
from display import tasks
from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestantReceivedPosition,
    Crew,
    NavigationTask,
    Person,
    Route,
    Team,
)
from display.utilities.calculator_termination_utilities import (
    DELETION_TERMINATION_TIMEOUT_SECONDS,
    KEY_BASE,
    cancel_termination_request,
    is_termination_requested,
    request_termination,
    stop_calculators,
)
from playback_tools import playback
from utilities.mock_utilities import TraccarMock

GPX = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
    b'<trkpt lat="60.0" lon="11.0"><time>2026-12-20T10:00:00Z</time></trkpt>'
    b'<trkpt lat="60.001" lon="11.001"><time>2026-12-20T10:00:10Z</time></trkpt>'
    b"</trkseg></trk></gpx>"
)


def redis_ttl(contestant_pk: int) -> int:
    """The key's remaining lifetime in Redis: -1 is no expiry, -2 no key."""
    durable = caches["durable"]
    key = durable.make_key(f"{KEY_BASE}_{contestant_pk}")
    return durable._cache.get_client(key).ttl(key)


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestTerminationRequestLifetime(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Termination Lifetime Contest",
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
            location="60, 11",
        )
        self.navigation_task = NavigationTask.create(
            name="Termination Lifetime Task",
            original_scorecard=get_default_scorecard(),
            route=Route.objects.create(name="Route"),
            contest=self.contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="A", last_name="B", email="termlife@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-TLF"))
        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now - datetime.timedelta(minutes=10),
            finished_by_time=now + datetime.timedelta(hours=2),
            tracker_start_time=now - datetime.timedelta(minutes=30),
            tracker_device_id="test_device",
            contestant_number=1,
        )
        # The test database's pks may be the dev database's too, and both share Redis: leave nothing behind.
        self.addCleanup(cancel_termination_request, self.contestant.pk)
        cancel_termination_request(self.contestant.pk)
        self.manager = get_user_model().objects.create(email="termlife-manager@example.com")
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)
        self.client.force_login(user=self.manager)

    def _url(self, action):
        return reverse(
            f"contestants-{action}",
            kwargs={
                "contest_pk": self.contest.pk,
                "navigationtask_pk": self.navigation_task.pk,
                "pk": self.contestant.pk,
            },
        )

    def _calculator_would_start(self) -> bool:
        """Whether the live paths would start a calculator for the contestant's next position."""
        with patch.object(tasks, "ContestantProcessor") as celery_processor:
            tasks.run_live_contestant_calculator(self.contestant.pk)
        with (
            patch.object(position_processor_process, "ContestantProcessor") as local_processor,
            patch.object(position_processor_process.connections, "close_all"),
        ):
            position_processor_process.calculator_process(self.contestant.pk)
        self.assertEqual(celery_processor.called, local_processor.called)
        return celery_processor.called

    # The lifetime

    def test_a_request_has_no_expiry(self, *args):
        request_termination(self.contestant.pk)
        self.assertEqual(-1, redis_ttl(self.contestant.pk))

    def test_a_request_outlives_the_old_five_minutes(self, *args):
        request_termination(self.contestant.pk)
        stored_at = is_termination_requested(self.contestant.pk)
        # Redis expires keys on its own clock, so this checks what a later read finds: the same request, and no
        # expiry that a later clock could reach.
        self.assertIsNotNone(stored_at)
        self.assertEqual(-1, redis_ttl(self.contestant.pk))
        self.assertEqual(stored_at, is_termination_requested(self.contestant.pk))

    def test_a_request_survives_the_default_cache_being_flushed(self, *args):
        # tracker-processor flushes the "default" cache on every start: the request is not kept there.
        request_termination(self.contestant.pk)
        self.assertIsNone(cache.get(f"{KEY_BASE}_{self.contestant.pk}"))
        self.assertIsNotNone(caches["durable"].get(f"{KEY_BASE}_{self.contestant.pk}"))

    def test_terminate_holds_without_expiry(self, *args):
        response = self.client.post(self._url("terminate"))
        self.assertEqual(200, response.status_code, response.content)
        self.assertEqual(-1, redis_ttl(self.contestant.pk))
        self.assertFalse(self._calculator_would_start())

    def test_a_deleted_contestant_s_request_expires(self, *args):
        pk = self.contestant.pk
        self.addCleanup(cancel_termination_request, pk)
        self.contestant.delete()
        ttl = redis_ttl(pk)
        self.assertGreater(ttl, 0)
        self.assertLessEqual(ttl, DELETION_TERMINATION_TIMEOUT_SECONDS)

    def test_stopping_calculators_before_a_delete_gives_the_request_an_expiry(self, *args):
        with patch("display.utilities.calculator_running_utilities.is_calculator_running", side_effect=[True, False]):
            self.assertTrue(stop_calculators([self.contestant.pk], timeout_seconds=5, poll_seconds=0))
        ttl = redis_ttl(self.contestant.pk)
        self.assertGreater(ttl, 0)
        self.assertLessEqual(ttl, DELETION_TERMINATION_TIMEOUT_SECONDS)

    # Reset, and what clears a request

    def test_a_reset_contestant_whose_positions_keep_coming_does_not_start_scoring_again(self, *args):
        response = self.client.post(self._url("reset"))
        self.assertEqual(200, response.status_code, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        # reset clears calculator_finished, so the request is the only thing keeping a new calculator from starting
        self.assertFalse(self.contestant.contestanttrack.calculator_finished)
        self.assertEqual(-1, redis_ttl(self.contestant.pk))
        self.assertFalse(self._calculator_would_start())

    def test_restart_after_reset_lets_a_calculator_start(self, *args):
        self.client.post(self._url("reset"))
        self.assertFalse(self._calculator_would_start())
        response = self.client.post(self._url("restart"))
        self.assertEqual(200, response.status_code, response.content)
        self.assertIsNone(is_termination_requested(self.contestant.pk))
        self.assertTrue(self._calculator_would_start())

    def _assert_clears_before_its_calculator_runs(self, recalculate):
        request_termination(self.contestant.pk)
        seen = []

        def processor(*args, **kwargs):
            seen.append(is_termination_requested(self.contestant.pk))
            return processor_instance

        with (
            patch.object(playback, "ContestantProcessor", side_effect=processor) as processor_class,
            patch.object(playback, "RedisQueue"),
        ):
            processor_instance = processor_class.return_value
            recalculate()
        self.assertEqual([None], seen)
        processor_instance.run.assert_called_once()
        self.assertIsNone(is_termination_requested(self.contestant.pk))

    def test_recalculation_from_traccar_clears_the_request(self, *args):
        position = {"deviceId": "test_device", "latitude": 60.0, "longitude": 11.0}
        with patch.object(Contestant, "get_traccar_track", return_value=[position]):
            self._assert_clears_before_its_calculator_runs(
                lambda: playback.recalculate_live_contestant(self.contestant)
            )

    def test_recalculation_from_stored_positions_clears_the_request(self, *args):
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=datetime.datetime.now(datetime.timezone.utc),
            latitude=60.0,
            longitude=11.0,
        )
        self._assert_clears_before_its_calculator_runs(
            lambda: playback.recalculate_from_existing_positions_sync(self.contestant)
        )

    def test_gpx_import_clears_the_request(self, *args):
        self._assert_clears_before_its_calculator_runs(lambda: playback.insert_gpx_file(self.contestant, GPX))
