"""Tests covering Cache-Control / Vary semantics that the CDN relies on.

Key invariants exercised here:
- Public slice responses must NOT carry `Vary: Cookie` (would defeat
  CDN caching by fragmenting per-user).
- Private slice responses MUST carry `Vary: Cookie` and a private
  Cache-Control so they cannot leak through the shared cache.
- Live slices must not 304 from ETag alone, since `track_version`
  doesn't bump on every position append.
"""

import datetime
from unittest.mock import patch

import redis
from django.test import SimpleTestCase, TransactionTestCase
from guardian.shortcuts import assign_perm

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestantReceivedPosition,
    Crew,
    MyUser,
    NavigationTask,
    Person,
    Route,
    Team,
)
from display.viewsets import SLICE_IMMUTABLE_GRACE_AFTER_FINISH, score_data_version
from utilities.mock_utilities import TraccarMock


def _far_past_minute_index() -> int:
    """Return a minute_index whose window ends well before 'now - 1 minute'."""
    return 0


def _live_minute_index() -> int:
    """Return a minute_index whose window straddles 'now' (so it is treated as live)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return int(now.timestamp() // 60)


class CDNCacheHeadersTests(TransactionTestCase):
    def setUp(self):
        self.traccar_patcher = patch("display.utilities.traccar_factory.Traccar")
        self.mock_traccar_class = self.traccar_patcher.start()
        self.mock_traccar_class.create_from_configuration.return_value = TraccarMock

        now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="TestContest",
            start_time=now - datetime.timedelta(days=1),
            finish_time=now + datetime.timedelta(days=1),
            is_public=True,
        )
        route = Route.objects.create(name="Route")
        self.navigation_task = NavigationTask.create(
            name="NavigationTask",
            original_scorecard=get_default_scorecard(),
            start_time=now - datetime.timedelta(hours=2),
            finish_time=now + datetime.timedelta(hours=2),
            route=route,
            contest=self.contest,
            is_public=True,
        )
        aeroplane = Aeroplane.objects.create(registration="LN-TEST")
        person = Person.objects.create(first_name="A", last_name="B", email="a@b.test")
        user = MyUser.objects.create(email="a@b.test", first_name="A", last_name="B")
        assign_perm("display.view_contest", user, self.contest)
        assign_perm("display.change_contest", user, self.contest)
        crew = Crew.objects.create(member1=person)
        team = Team.objects.create(crew=crew, aeroplane=aeroplane)

        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now - datetime.timedelta(hours=1),
            contestant_number=1,
            tracker_start_time=now - datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=1),
        )
        # Authenticate so private contests are visible to this user (as they are the pilot/owner)
        self.client.force_login(user)

    def tearDown(self):
        self.traccar_patcher.stop()

    def _slice_url(self, minute_index: int, count: int = 1) -> str:
        url = f"/api/v1/contestant/{self.contestant.pk}/slice/{minute_index}/"
        if count != 1:
            url += f"?count={count}"
        return url

    def _slice_versioned_url(self, minute_index: int, version) -> str:
        return f"/api/v1/contestant/{self.contestant.pk}/slice/{minute_index}/{version}/"

    def _track_url(self) -> str:
        return f"/api/v1/contestant/{self.contestant.pk}/track/"

    def _track_versioned_url(self, version) -> str:
        return f"/api/v1/contestant/{self.contestant.pk}/track/{version}/"

    def _score_data_versioned_url(self, version) -> str:
        return f"/api/v1/contestant/{self.contestant.pk}/score_data/{version}/"

    def _make_public(self):
        self.navigation_task.is_public = True
        self.navigation_task.save(update_fields=["is_public"])
        self.contest.is_public = True
        self.contest.save(update_fields=["is_public"])

    def _make_private(self):
        self.navigation_task.is_public = False
        self.navigation_task.save(update_fields=["is_public"])
        self.contest.is_public = False
        self.contest.save(update_fields=["is_public"])

    # --- 1. Public slice is CDN-cacheable ---
    def test_public_finished_slice_is_publicly_cacheable_without_cookie_vary(self):
        self._make_public()
        response = self.client.get(self._slice_url(_far_past_minute_index()))
        self.assertEqual(response.status_code, 200)
        cache_control = response["Cache-Control"]
        self.assertIn("public", cache_control)
        self.assertIn("immutable" if "immutable" in cache_control else "max-age=", cache_control)
        # Vary: Cookie on a public response would shatter the CDN cache.
        vary = response.get("Vary", "")
        self.assertNotIn("Cookie", vary)
        self.assertNotIn("Authorization", vary)

    def test_public_live_slice_has_short_max_age_without_cookie_vary(self):
        self._make_public()
        response = self.client.get(self._slice_url(_live_minute_index()))
        self.assertEqual(response.status_code, 200)
        self.assertIn("max-age=5", response["Cache-Control"])
        self.assertIn("public", response["Cache-Control"])
        self.assertNotIn("Cookie", response.get("Vary", ""))

    # --- 2. Private slice never leaks through CDN ---
    def test_private_slice_returns_private_cache_control_with_cookie_vary(self):
        self._make_private()
        response = self.client.get(self._slice_url(_far_past_minute_index()))
        self.assertEqual(response.status_code, 200)
        self.assertIn("private", response["Cache-Control"])
        # Private endpoints must Vary on Cookie so the CDN never serves
        # one user's response to another.
        self.assertIn("Cookie", response.get("Vary", ""))

    # --- 3. ETag short-circuit only fires for finished slices ---
    def test_live_slice_can_304_if_data_unchanged(self):
        """With data-dependent ETags (including position count), even a live
        slice can safely return 304 if no new positions have arrived."""
        self._make_public()
        live_index = _live_minute_index()

        # Add a position inside the live window.
        window_start = datetime.datetime.fromtimestamp(live_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )

        first = self.client.get(self._slice_url(live_index))
        self.assertEqual(first.status_code, 200)
        etag = first["ETag"]

        # If data hasn't changed, 304 is now allowed.
        second = self.client.get(self._slice_url(live_index), HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(second.status_code, 304)

        # But if data IS added, ETag MUST change and return 200.
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=20),
            latitude=60.1,
            longitude=11.1,
        )
        third = self.client.get(self._slice_url(live_index), HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(third.status_code, 200)
        self.assertEqual(len(third.json()), 2)

    def test_finished_slice_returns_304_with_matching_etag(self):
        self._make_public()
        first = self.client.get(self._slice_url(_far_past_minute_index()))
        self.assertEqual(first.status_code, 200)
        etag = first["ETag"]

        second = self.client.get(self._slice_url(_far_past_minute_index()), HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(second.status_code, 304)

    # --- 3b. Unversioned "finished" URLs must never get the 1-year cache, since their
    # cache key can't change when track_version bumps on a restart. Versioned URLs can,
    # since a restart changes the URL itself. ---
    def test_unversioned_finished_slice_never_gets_the_one_year_cache(self):
        self._make_public()
        minute_index = _far_past_minute_index()
        window_start = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        response = self.client.get(self._slice_url(minute_index))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_versioned_finished_slice_gets_the_one_year_cache(self):
        self._make_public()
        minute_index = _far_past_minute_index()
        window_start = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        response = self.client.get(self._slice_versioned_url(minute_index, self.contestant.track_version))

        self.assertEqual(response.status_code, 200)
        self.assertIn("s-maxage=31536000", response["Cache-Control"])

    # --- 3b-i. finished_by_time passing must not freeze a slice while the calculator is behind. ---
    def _versioned_slice_after_finish(self, finished_ago: datetime.timedelta, calculator_finished: bool):
        self._make_public()
        minute_index = _far_past_minute_index()
        window_start = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )
        Contestant.objects.filter(pk=self.contestant.pk).update(
            finished_by_time=datetime.datetime.now(datetime.timezone.utc) - finished_ago
        )
        self.contestant.refresh_from_db()
        self.contestant.contestanttrack.calculator_finished = calculator_finished
        self.contestant.contestanttrack.save()
        return self.client.get(self._slice_versioned_url(minute_index, self.contestant.track_version))

    def test_slice_after_finished_by_time_with_running_calculator_is_cached_briefly(self):
        response = self._versioned_slice_after_finish(datetime.timedelta(hours=1), calculator_finished=False)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_slice_with_finished_calculator_gets_the_one_year_cache_even_before_finished_by_time(self):
        response = self._versioned_slice_after_finish(datetime.timedelta(hours=-1), calculator_finished=True)
        self.assertIn("s-maxage=31536000", response["Cache-Control"])

    def test_slice_long_after_finished_by_time_gets_the_one_year_cache_without_calculator_finish(self):
        response = self._versioned_slice_after_finish(
            SLICE_IMMUTABLE_GRACE_AFTER_FINISH + datetime.timedelta(hours=1), calculator_finished=False
        )
        self.assertIn("s-maxage=31536000", response["Cache-Control"])

    # --- 3b-ii. A caller cannot forge a future/mismatched version to poison the CDN: the
    # versioned route must validate the path's version against the contestant's actual
    # current one before granting the 1-year cache, or the current (soon-to-be-stale) data
    # would be cached under a URL that a genuine future restart later reaches for real. ---
    def test_slice_with_mismatched_version_does_not_get_the_one_year_cache(self):
        self._make_public()
        minute_index = _far_past_minute_index()
        window_start = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        forged_version = self.contestant.track_version + 1000
        response = self.client.get(self._slice_versioned_url(minute_index, forged_version))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_track_with_mismatched_version_does_not_get_the_one_year_cache(self):
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        forged_version = self.contestant.track_version + 1000
        response = self.client.get(self._track_versioned_url(forged_version))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_score_data_with_mismatched_version_does_not_get_the_one_year_cache(self):
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        forged_version = f"{self.contestant.track_version + 1000}-{self.contestant.score_version + 1000}"
        response = self.client.get(self._score_data_versioned_url(forged_version))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_score_data_with_matching_version_gets_the_one_year_cache(self):
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        version = score_data_version(self.contestant)
        response = self.client.get(self._score_data_versioned_url(version))

        self.assertEqual(response.status_code, 200)
        self.assertIn("s-maxage=31536000", response["Cache-Control"])

    def test_score_data_cached_before_the_format_changed_does_not_get_the_one_year_cache(self):
        # A finished flight's copy cached for a year before gate_results was added would keep the debrief empty: the
        # old version (without the format) and the old ETag no longer count as the current data.
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        old_version = f"{self.contestant.track_version}-{self.contestant.score_version}"
        response = self.client.get(self._score_data_versioned_url(old_version))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])
        self.assertIn("gate_results", response.json())

        old_etag = f'"{self.contestant.pk}-{old_version}-scores"'
        revalidated = self.client.get(self._score_data_versioned_url(old_version), HTTP_IF_NONE_MATCH=old_etag)
        self.assertEqual(revalidated.status_code, 200)

    def test_unversioned_finished_track_never_gets_the_one_year_cache(self):
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        response = self.client.get(self._track_url())

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("s-maxage=31536000", response["Cache-Control"])

    def test_versioned_finished_track_gets_the_one_year_cache(self):
        self._make_public()
        self.contestant.contestanttrack.calculator_finished = True
        self.contestant.contestanttrack.save()

        response = self.client.get(self._track_versioned_url(self.contestant.track_version))

        self.assertEqual(response.status_code, 200)
        self.assertIn("s-maxage=31536000", response["Cache-Control"])

    # --- 3c. Restarting a contestant's calculator must change the versioned URL, so a CDN
    # entry cached before the restart is simply never requested again (regression test for
    # the "stale track still visible after restart" bug report). ---
    def test_slice_versioned_url_changes_after_restarting_the_calculator(self):
        self._make_public()
        minute_index = _far_past_minute_index()
        window_start = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            time=window_start + datetime.timedelta(seconds=10),
            latitude=60.0,
            longitude=11.0,
        )
        old_version = self.contestant.track_version
        old_url = self._slice_versioned_url(minute_index, old_version)
        before_restart = self.client.get(old_url)
        self.assertEqual(len(before_restart.json()), 1)

        self.contestant.reset_track_and_score()
        self.contestant.refresh_from_db()
        new_version = self.contestant.track_version

        self.assertNotEqual(old_version, new_version)
        new_url = self._slice_versioned_url(minute_index, new_version)
        self.assertNotEqual(old_url, new_url)

        after_restart = self.client.get(new_url)
        self.assertEqual(after_restart.json(), [])

    # --- 4. count parameter is bounded ---
    def test_count_above_60_is_rejected(self):
        self._make_public()
        response = self.client.get(self._slice_url(0, count=120))
        self.assertEqual(response.status_code, 400)
        # Error responses must not be cacheable.
        self.assertIn("no-store", response["Cache-Control"])

    def test_count_zero_or_negative_is_rejected(self):
        self._make_public()
        response = self.client.get(self._slice_url(0, count=0))
        self.assertEqual(response.status_code, 400)


class CDNSafetyMiddlewareDefaultsTests(TransactionTestCase):
    """Covers the middleware's defaulting behaviour for endpoints that
    don't set Cache-Control explicitly."""

    def test_unknown_api_path_defaults_to_private_no_cache_with_vary(self):
        # A 404 from /api/... still goes through the middleware.
        response = self.client.get("/api/v1/does-not-exist/")
        self.assertEqual(response.status_code, 404)
        cache_control = response["Cache-Control"]
        # 404 falls through the auth-error branch only for 400/401/403, so
        # we only assert the broader "not publicly cacheable" property.
        self.assertNotIn("public", cache_control)
        # Vary must include Cookie so the CDN doesn't cache cross-user.
        self.assertIn("Cookie", response.get("Vary", ""))

    def test_non_api_path_is_not_touched_by_middleware(self):
        # Middleware should leave non-/api responses alone — Cache-Control
        # may be absent, and that's fine.
        response = self.client.get("/")
        # We don't assert specific headers, only that no CDN safety logic
        # crashed. A 200, 302, or 404 are all acceptable here.
        self.assertIn(response.status_code, (200, 301, 302, 404))


class GetContestListVersionRedisOutageTests(SimpleTestCase):
    """
    Regression test for GH #706: a Redis outage used to make get_contest_list_version()
    (and therefore every contest list/detail request) raise redis.exceptions.ConnectionError
    and 500, instead of degrading to an always-fresh version.
    """

    def test_falls_back_to_a_fresh_version_instead_of_raising(self):
        from display.viewsets import get_contest_list_version

        with patch("display.viewsets.cache.get", side_effect=redis.exceptions.ConnectionError("boom")):
            version = get_contest_list_version()

        self.assertIsInstance(version, int)
