"""
Four small consistency fixes:

1. contest_list_version is bumped atomically, only once the change is committed, and not for Contestant saves that
   touch only fields the contest lists do not show (the position processor's and the calculators' housekeeping).
2. Contestant.reset_track_and_score() is all or nothing, and its websocket messages wait for the commit.
3. The calculator pool scaler aborts a reconcile (no shrink) when it cannot read the queue depth.
4. The contest detail ETag depends on the viewer, so a browser that fetched it signed out gets the signed-in body
   after signing in instead of a 304.
"""

import datetime
import re
from unittest.mock import MagicMock, patch

import redis
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APITestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestantTrack,
    Crew,
    MyUser,
    NavigationTask,
    Person,
    Route,
    ScoreLogEntry,
    Team,
    TrackAnnotation,
)
from display.signals import CONTEST_LIST_VERSION_KEY, bump_contest_list_version, invalidate_contest_list_cache
from utilities.mock_utilities import TraccarMock


class ContestantFixtureMixin:
    def make_contestant(self):
        self.traccar_patcher = patch("display.utilities.traccar_factory.Traccar")
        self.traccar_patcher.start().create_from_configuration.return_value = TraccarMock
        self.addCleanup(self.traccar_patcher.stop)
        now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Consistency contest",
            start_time=now - datetime.timedelta(days=1),
            finish_time=now + datetime.timedelta(days=1),
            is_public=True,
        )
        self.navigation_task = NavigationTask.create(
            name="Task",
            original_scorecard=get_default_scorecard(),
            start_time=now - datetime.timedelta(hours=2),
            finish_time=now + datetime.timedelta(hours=2),
            route=Route.objects.create(name="Route"),
            contest=self.contest,
            is_public=True,
        )
        person = Person.objects.create(first_name="A", last_name="B", email="consistency@b.test")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration="LN-CON")
        )
        return Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now - datetime.timedelta(hours=1),
            contestant_number=1,
            tracker_start_time=now - datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=1),
        )


class ContestListVersionTests(ContestantFixtureMixin, TestCase):
    def setUp(self):
        self.contestant = self.make_contestant()
        cache.set(CONTEST_LIST_VERSION_KEY, 1000, timeout=None)

    def version(self):
        return cache.get(CONTEST_LIST_VERSION_KEY)

    def test_bumped_only_after_the_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.contest.name = "Renamed"
            self.contest.save()
            # A list request now would still read the old rows: the version must not have changed yet
            self.assertEqual(1000, self.version())
        self.assertTrue(callbacks)
        for callback in callbacks:
            callback()
        self.assertGreater(self.version(), 1000)

    def test_not_bumped_on_a_rollback(self):
        from django.db import transaction

        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    self.contest.name = "Rolled back"
                    self.contest.save()
                    raise RuntimeError
            except RuntimeError:
                pass
        self.assertEqual(1000, self.version())

    def test_not_bumped_on_calculator_and_processor_housekeeping_saves(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.contestant.has_been_tracked_by_simulator = True
            self.contestant.save(update_fields=("has_been_tracked_by_simulator",))
            self.contestant.note_blocked_positions()
            self.contestant.note_mock_positions()
        self.assertEqual([], callbacks)
        self.assertEqual(1000, self.version())

    def test_bumped_on_saves_of_fields_the_lists_show(self):
        # finished_by_time is in the active contestants ticker; a save without update_fields may change anything
        for update_fields in (["finished_by_time"], ["finished_by_time", "mock_positions_at"], None):
            before = self.version()
            with self.captureOnCommitCallbacks(execute=True):
                self.contestant.save(update_fields=update_fields)
            self.assertGreater(self.version(), before, update_fields)

    def test_other_models_are_not_filtered_by_update_fields(self):
        with self.captureOnCommitCallbacks(execute=True):
            invalidate_contest_list_cache(Contest, update_fields=frozenset({"mock_positions_at"}))
        self.assertEqual(1001, self.version())

    def test_bump_is_an_atomic_increment(self):
        with patch.object(cache, "set", side_effect=AssertionError("must not set")):
            bump_contest_list_version()
            bump_contest_list_version()
        self.assertEqual(1002, self.version())

    def test_missing_key_starts_at_a_timestamp(self):
        cache.delete(CONTEST_LIST_VERSION_KEY)
        before = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        bump_contest_list_version()
        self.assertGreaterEqual(self.version(), before)

    def test_missing_key_created_concurrently_is_incremented_not_overwritten(self):
        cache.delete(CONTEST_LIST_VERSION_KEY)
        real_add = cache.add

        def someone_else_first(key, value, timeout=None):
            # Another process creates the key between our failed incr and our add
            real_add(key, 5_000_000_000, timeout=None)
            return False

        with patch.object(cache, "add", side_effect=someone_else_first):
            bump_contest_list_version()
        self.assertEqual(5_000_000_001, self.version())

    def test_a_redis_error_is_logged_not_raised_and_never_lowers_the_version(self):
        with patch.object(cache, "incr", side_effect=redis.exceptions.ConnectionError("down")):
            bump_contest_list_version()
        self.assertEqual(1000, self.version())


class ResetTrackAndScoreTests(ContestantFixtureMixin, TestCase):
    def setUp(self):
        self.contestant = self.make_contestant()
        now = datetime.datetime.now(datetime.timezone.utc)
        entry = ScoreLogEntry.objects.create(contestant=self.contestant, time=now, gate="SP", message="late", points=3)
        TrackAnnotation.objects.create(
            contestant=self.contestant,
            score_log_entry=entry,
            latitude=60,
            longitude=11,
            message="late",
            type="anomaly",
            time=now,
        )

    def test_a_failure_part_way_rolls_everything_back_and_sends_nothing(self):
        with (
            patch.object(ContestantTrack, "reset", side_effect=RuntimeError("boom")),
            patch("websocket_channels._group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            with self.assertRaises(RuntimeError):
                self.contestant.reset_track_and_score()
        self.assertEqual(1, ScoreLogEntry.objects.filter(contestant=self.contestant).count())
        self.assertEqual(1, TrackAnnotation.objects.filter(contestant=self.contestant).count())
        group_send.assert_not_called()

    def test_a_successful_reset_deletes_and_builds_and_sends_the_messages_after_the_commit(self):
        track_version = self.contestant.track_version
        with (
            patch("websocket_channels._group_send") as group_send,
            patch("websocket_channels.generate_contestant_data_block", return_value={}) as build,
        ):
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                self.contestant.reset_track_and_score()
            # Nothing built from the half-reset state, nothing sent before the commit
            build.assert_not_called()
            group_send.assert_not_called()
            for callback in callbacks:
                callback()
            self.assertTrue(build.called)
            self.assertTrue(group_send.called)
            # Built from the contestant as committed: the final versions
            built_for = build.call_args_list[0].args[0]
            self.assertEqual(track_version + 1, built_for.track_version)
        # clear_cards() logs "Removed card all cards" before the log is deleted: the log ends up empty
        self.assertFalse(ScoreLogEntry.objects.filter(contestant=self.contestant).exists())
        self.assertFalse(TrackAnnotation.objects.filter(contestant=self.contestant).exists())
        self.assertEqual(track_version + 1, self.contestant.track_version)

    def test_the_tasks_tracks_are_locked_in_primary_key_order_before_any_write(self):
        # The same order as task_scoring._recompute, which the reset calls: no deadlock with a concurrent recompute
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        now = datetime.datetime.now(datetime.timezone.utc)
        other_team = Team.objects.create(
            crew=Crew.objects.create(
                member1=Person.objects.create(first_name="C", last_name="D", email="consistency-other@b.test")
            ),
            aeroplane=Aeroplane.objects.create(registration="LN-COO"),
        )
        other = Contestant.objects.create(
            team=other_team,
            navigation_task=self.navigation_task,
            takeoff_time=now - datetime.timedelta(hours=1),
            contestant_number=2,
            tracker_start_time=now - datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=1),
        )
        with CaptureQueriesContext(connection) as captured:
            other.reset_track_and_score()
        statements = [query["sql"].upper() for query in captured.captured_queries]
        first_write = next(
            index for index, sql in enumerate(statements) if sql.startswith(("DELETE", "UPDATE", "INSERT"))
        )
        first_lock = next(index for index, sql in enumerate(statements) if "FOR UPDATE" in sql)
        self.assertLess(first_lock, first_write)
        lock = statements[first_lock]
        self.assertIn("CONTESTANTTRACK", lock)
        # Both tracks of the task, the other contestant's too, in ascending primary key order
        in_list = re.search(r"CONTESTANT_ID[`\"]? IN \(([^)]*)\)", lock)
        self.assertIsNotNone(in_list, lock)
        self.assertEqual({self.contestant.pk, other.pk}, {int(pk) for pk in in_list.group(1).split(",")})
        # MySQL may name the column or, when only the primary key is selected, its position ("ORDER BY 1")
        self.assertRegex(lock, r"SELECT [`\"]?DISPLAY_CONTESTANTTRACK[`\"]?\.[`\"]?ID[`\"]?")
        self.assertRegex(lock, r"ORDER BY ([`\"]?DISPLAY_CONTESTANTTRACK[`\"]?\.[`\"]?ID[`\"]?|1) ASC")

    def test_a_failing_publication_after_the_commit_does_not_stop_the_caller(self):
        with (
            patch("websocket_channels._group_send"),
            patch.object(Contestant.objects, "in_bulk", side_effect=RuntimeError("database gone")),
        ):
            with self.assertLogs("websocket_channels", level="ERROR"):
                # The callbacks run (and would raise) when this block ends
                with self.captureOnCommitCallbacks(execute=True):
                    self.contestant.reset_track_and_score()
                the_caller_went_on = True
        self.assertTrue(the_caller_went_on)
        self.assertFalse(ScoreLogEntry.objects.filter(contestant=self.contestant).exists())


class ScalerQueuedCountRedisErrorTests(TestCase):
    CONFIG = {
        "prewarm_minutes": 10,
        "slots_per_pod": 12,
        "max_replicas": 10,
        "deployment": "live-calculator",
        "namespace": "default",
    }

    @patch("calculator_pool_scaler.count_all_running", return_value=0)
    @patch("calculator_pool_scaler._current_replicas", return_value=2)
    @patch("calculator_pool_scaler._scheduled_contestant_pks", return_value=[])
    def test_a_redis_error_reading_the_queue_aborts_instead_of_shrinking(self, *args):
        from calculator_pool_scaler import _reconcile_once, _run_iteration

        broker = MagicMock()
        broker.llen.side_effect = redis.exceptions.ConnectionError("broker down")
        with patch("calculator_pool_scaler._patch_replicas") as patch_replicas:
            with self.assertRaises(redis.exceptions.RedisError):
                _reconcile_once(MagicMock(), broker, MagicMock(), self.CONFIG)
            # The loop counts a failed poll and carries on, still without scaling
            self.assertEqual(1, _run_iteration(MagicMock(), broker, MagicMock(), self.CONFIG, 0))
        patch_replicas.assert_not_called()


class ContestDetailEtagPerViewerTests(APITestCase):
    def setUp(self):
        self.contest = Contest.objects.create(
            name="Etag contest",
            time_zone="Europe/Oslo",
            start_time="2026-10-01T09:00:00+00:00",
            finish_time="2026-10-01T17:00:00+00:00",
            location="60.0,11.0",
            is_public=True,
            is_featured=True,
        )
        self.user = MyUser.objects.create(email="etag-viewer@example.com")
        self.other_user = MyUser.objects.create(email="etag-other@example.com")
        self.url = f"/api/v1/contests/{self.contest.pk}/"

    def test_signing_in_does_not_revalidate_the_anonymous_body(self):
        anonymous = self.client.get(self.url)
        self.assertEqual(200, anonymous.status_code)
        self.assertEqual("public, no-cache, stale-while-revalidate=86400", anonymous["Cache-Control"])
        # Anonymous viewers share the public copy
        self.assertEqual(304, self.client.get(self.url, HTTP_IF_NONE_MATCH=anonymous["ETag"]).status_code)

        self.client.force_login(self.user)
        signed_in = self.client.get(self.url, HTTP_IF_NONE_MATCH=anonymous["ETag"])
        self.assertEqual(200, signed_in.status_code)
        self.assertNotEqual(anonymous["ETag"], signed_in["ETag"])
        self.assertEqual("private, no-cache", signed_in["Cache-Control"])
        self.assertEqual(304, self.client.get(self.url, HTTP_IF_NONE_MATCH=signed_in["ETag"]).status_code)

        # Nor does another user's
        self.client.force_login(self.other_user)
        other = self.client.get(self.url, HTTP_IF_NONE_MATCH=signed_in["ETag"])
        self.assertEqual(200, other.status_code)
        self.assertNotEqual(signed_in["ETag"], other["ETag"])

        # Nor does signing out reuse the signed-in body
        self.client.logout()
        self.assertEqual(200, self.client.get(self.url, HTTP_IF_NONE_MATCH=other["ETag"]).status_code)
