"""
Tests for ContestantViewSet's terminate/restart/reset REST actions - the API equivalents of the
classic terminate_contestant_calculator/restart_contestant_calculator/reset_contestant_calculator
views (views.py), added as part of migrating navigationtask_detail.html to the React SPA.

reset differs from restart only in that it does NOT call cancel_termination_request() afterwards
- see test_reset_leaves_termination_in_effect_but_restart_does_not.
"""

import datetime
from unittest.mock import PropertyMock, patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    ContestSummary,
    Contestant,
    ContestantReceivedPosition,
    ContestantUploadedTrack,
    Crew,
    NavigationTask,
    Person,
    Route,
    Team,
    TaskSummary,
    TeamTestScore,
)
from display.services import tracking_window
from display.utilities.simulator_policy import FLIGHT_MODE_SIMULATOR
from display.tests.test_termination_request_lifetime import preserve_termination_request
from display.utilities.calculator_termination_utilities import is_termination_requested, request_termination
from utilities.mock_utilities import TraccarMock

TRACKER_POSITION = {"deviceId": "test_device", "latitude": 60.0, "longitude": 11.0}


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContestantCalculatorLifecycleRestActions(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        self.contest = Contest.objects.create(
            name="Calculator Lifecycle Contest",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1),
            location="60, 11",
        )
        route = Route.objects.create(name="Route")
        now = datetime.datetime.now(datetime.timezone.utc)
        self.navigation_task = NavigationTask.create(
            name="Calculator Lifecycle Task",
            original_scorecard=get_default_scorecard(),
            route=route,
            contest=self.contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="A", last_name="B", email="lifecycle@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-LFC"))
        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now + datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=2),
            tracker_start_time=now + datetime.timedelta(minutes=30),
            tracker_device_id="test_device",
            contestant_number=1,
        )
        # A termination request has no expiry, and the test database's pks may be the dev database's too (both share
        # Redis): put back what was there.
        preserve_termination_request(self, self.contestant.pk)
        self.manager = get_user_model().objects.create(email="lifecycle-manager@example.com")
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

    def test_terminate_calls_blocking_termination_and_succeeds(self, *args):
        with patch("display.models.contestant.Contestant.blocking_request_calculator_termination") as mock_terminate:
            response = self.client.post(self._url("terminate"))
        self.assertEqual(response.status_code, 200, response.content)
        mock_terminate.assert_called_once()

    def test_terminate_returns_409_on_timeout(self, *args):
        with patch(
            "display.models.contestant.Contestant.blocking_request_calculator_termination",
            side_effect=TimeoutError,
        ):
            response = self.client.post(self._url("terminate"))
        self.assertEqual(response.status_code, 409, response.content)

    def test_restart_resets_track_and_cancels_termination(self, *args):
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])
        request_termination(self.contestant.pk)

        with patch("display.models.contestant.Contestant.blocking_request_calculator_termination"):
            response = self.client.post(self._url("restart"))

        self.assertEqual(response.status_code, 200, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, self.navigation_task.scorecard.initial_score)
        self.assertIsNone(is_termination_requested(self.contestant.pk))

    def test_restart_returns_409_on_timeout_without_resetting(self, *args):
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])

        with patch(
            "display.models.contestant.Contestant.blocking_request_calculator_termination",
            side_effect=TimeoutError,
        ):
            response = self.client.post(self._url("restart"))

        self.assertEqual(response.status_code, 409, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, 42)

    def test_reset_resets_track_but_leaves_termination_in_effect(self, *args):
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])
        request_termination(self.contestant.pk)

        with patch("display.models.contestant.Contestant.blocking_request_calculator_termination"):
            response = self.client.post(self._url("reset"))

        self.assertEqual(response.status_code, 200, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, self.navigation_task.scorecard.initial_score)
        self.assertIsNotNone(is_termination_requested(self.contestant.pk))

    def test_reset_returns_409_on_timeout_without_resetting(self, *args):
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])

        with patch(
            "display.models.contestant.Contestant.blocking_request_calculator_termination",
            side_effect=TimeoutError,
        ):
            response = self.client.post(self._url("reset"))

        self.assertEqual(response.status_code, 409, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, 42)

    def test_reset_leaves_termination_in_effect_but_restart_does_not(self, *args):
        # Isolates exactly what each action does with the termination flag afterwards -
        # blocking_request_calculator_termination() is mocked out (it would itself set this
        # flag as a side effect of stopping the calculator).
        request_termination(self.contestant.pk)
        with patch("display.models.contestant.Contestant.blocking_request_calculator_termination"):
            self.client.post(self._url("reset"))
        self.assertIsNotNone(is_termination_requested(self.contestant.pk))

        request_termination(self.contestant.pk)
        with patch("display.models.contestant.Contestant.blocking_request_calculator_termination"):
            self.client.post(self._url("restart"))
        self.assertIsNone(is_termination_requested(self.contestant.pk))

    def test_actions_require_change_contest_permission(self, *args):
        viewer = get_user_model().objects.create(email="lifecycle-viewer@example.com")
        assign_perm("view_contest", viewer, self.contest)
        self.client.force_login(user=viewer)

        for action in ("terminate", "restart", "reset"):
            with patch(
                "display.models.contestant.Contestant.blocking_request_calculator_termination"
            ) as mock_terminate:
                response = self.client.post(self._url(action))
            self.assertEqual(response.status_code, 403, f"{action}: {response.content}")
            mock_terminate.assert_not_called()

    def test_actions_reject_get(self, *args):
        for action in ("terminate", "restart", "reset"):
            response = self.client.get(self._url(action))
            self.assertEqual(response.status_code, 405, f"{action}: {response.content}")

    def test_actions_reject_cross_site_post_without_csrf_token(self, *args):
        # Regression test for a coverage gap left by the navigationtask_detail.html -> SPA
        # migration: the classic views' equivalent test (test_destructive_views_require_post.py)
        # proved they weren't accidentally @csrf_exempt using a strict enforce_csrf_checks
        # client; that proof was lost when the legacy views were deleted, even though this
        # module's own docstring asserts "CSRF is enforced by SessionAuthentication the same as
        # any other authenticated POST". Pin that claim so a future change (e.g. switching
        # ContestantViewSet to TokenAuthentication, which doesn't enforce CSRF) fails loudly
        # instead of silently reopening the hole the deleted test used to catch.
        strict_client = APIClient(enforce_csrf_checks=True)
        strict_client.force_login(user=self.manager)
        for action in ("terminate", "restart", "reset"):
            with patch(
                "display.models.contestant.Contestant.blocking_request_calculator_termination"
            ) as mock_terminate:
                response = strict_client.post(self._url(action))
            self.assertEqual(response.status_code, 403, f"{action}: {response.content}")
            mock_terminate.assert_not_called()


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContestantRecalculateTrackRestAction(APITestCase):
    """ContestantViewSet.recalculate_track - REST equivalent of the classic
    revert_uploaded_gpx_track_for_contestant view ("Recalculate live track")."""

    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        self.contest = Contest.objects.create(
            name="Recalculate Track Contest",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1),
            location="60, 11",
        )
        route = Route.objects.create(name="Route")
        now = datetime.datetime.now(datetime.timezone.utc)
        self.navigation_task = NavigationTask.create(
            name="Recalculate Track Task",
            original_scorecard=get_default_scorecard(),
            route=route,
            contest=self.contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="A", last_name="B", email="recalc-track@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-RCT"))
        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now + datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=2),
            tracker_start_time=now + datetime.timedelta(minutes=30),
            tracker_device_id="test_device",
            contestant_number=1,
        )
        self.manager = get_user_model().objects.create(email="recalc-track-manager@example.com")
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)
        self.client.force_login(user=self.manager)
        self.url = reverse(
            "contestants-recalculate-track",
            kwargs={
                "contest_pk": self.contest.pk,
                "navigationtask_pk": self.navigation_task.pk,
                "pk": self.contestant.pk,
            },
        )

    @patch("display.viewsets.tracker_track", return_value=[TRACKER_POSITION])
    @patch("display.viewsets.recalculate_contestant_keeping_stored_positions")
    def test_dispatches_recalculation_without_deleting_anything(self, mock_recalculate, _mock_tracker, *args):
        # The stored positions and the score are left to the task, which replaces them only once it has new positions
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant, time=datetime.datetime.now(datetime.timezone.utc), latitude=60, longitude=11
        )

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 200, response.content)
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, 42)
        self.assertEqual(self.contestant.contestantreceivedposition_set.count(), 1)
        mock_recalculate.apply_async.assert_called_once_with((self.contestant.pk,))
        self.assertIn("queued", response.json()["detail"])
        self.assertIn("from the tracker", response.json()["detail"])

    @patch("display.viewsets.tracker_track", return_value=[])
    @patch("display.viewsets.recalculate_contestant_keeping_stored_positions")
    def test_refuses_without_positions_in_the_tracker_and_changes_nothing(self, mock_recalculate, _mock_tracker, *args):
        self.contestant.contestanttrack.score = 42
        self.contestant.contestanttrack.save(update_fields=["score"])
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant, time=datetime.datetime.now(datetime.timezone.utc), latitude=60, longitude=11
        )

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("Nothing was changed", response.json()["detail"])
        mock_recalculate.apply_async.assert_not_called()
        self.contestant.contestanttrack.refresh_from_db()
        self.assertEqual(self.contestant.contestanttrack.score, 42)
        self.assertEqual(self.contestant.contestantreceivedposition_set.count(), 1)

    @patch("display.viewsets.tracker_track", side_effect=ConnectionError("Traccar is down"))
    @patch("display.viewsets.recalculate_contestant_keeping_stored_positions")
    def test_refuses_when_the_tracker_cannot_be_reached(self, mock_recalculate, _mock_tracker, *args):
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 503, response.content)
        self.assertIn("Nothing was changed", response.json()["detail"])
        mock_recalculate.apply_async.assert_not_called()

    @patch("display.viewsets.tracker_track")
    @patch("display.viewsets.recalculate_contestant_keeping_stored_positions")
    def test_an_uploaded_track_is_kept_and_said_to_be_recalculated_from_the_upload(
        self, mock_recalculate, mock_tracker, *args
    ):
        ContestantUploadedTrack.objects.create(contestant=self.contestant, track=[{"latitude": 60, "longitude": 11}])

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(ContestantUploadedTrack.objects.filter(contestant=self.contestant).exists())
        mock_recalculate.apply_async.assert_called_once_with((self.contestant.pk,))
        self.assertIn("uploaded", response.json()["detail"])
        mock_tracker.assert_not_called()

    @patch("display.viewsets.is_calculator_running", return_value=True)
    @patch("display.viewsets.recalculate_contestant_keeping_stored_positions")
    def test_refuses_while_calculator_is_running(self, mock_recalculate, _mock_running, *args):
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 409, response.content)
        mock_recalculate.apply_async.assert_not_called()


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContestantRecalculateWithStartTimeRestAction(APITransactionTestCase):
    """ContestantViewSet.recalculate_with_start_time - REST equivalent of the classic
    ContestantRecalculateWithStartTimeView. Replaces the contestant with a new one (new pk)
    sharing the same team/positions/uploaded track but a new starting-point-derived schedule.

    Uses APITransactionTestCase (not APITestCase) so the action's transaction.on_commit()
    callback (dispatching the recalculation task) actually fires - APITestCase/TestCase wrap
    each test in an outer atomic block that's rolled back, not committed, so on_commit hooks
    registered inside it never run.
    """

    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        self.contest = Contest.objects.create(
            name="Recalculate Start Time Contest",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1),
            location="60, 11",
        )
        route = Route.objects.create(name="Route")
        now = datetime.datetime.now(datetime.timezone.utc)
        self.navigation_task = NavigationTask.create(
            name="Recalculate Start Time Task",
            original_scorecard=get_default_scorecard(),
            route=route,
            contest=self.contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
            minutes_to_landing=10,
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="A", last_name="B", email="recalc-start@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-RCS"))
        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now + datetime.timedelta(hours=1),
            finished_by_time=now + datetime.timedelta(hours=2),
            tracker_start_time=now + datetime.timedelta(minutes=30),
            tracker_device_id="test_device",
            contestant_number=1,
            minutes_to_starting_point=8,
        )
        self.manager = get_user_model().objects.create(email="recalc-start-manager@example.com")
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)
        self.client.force_login(user=self.manager)
        self.url = reverse(
            "contestants-recalculate-with-start-time",
            kwargs={
                "contest_pk": self.contest.pk,
                "navigationtask_pk": self.navigation_task.pk,
                "pk": self.contestant.pk,
            },
        )

    @patch("display.viewsets.recalculate_existing_positions")
    @patch(
        "display.models.contestant.Contestant.flight_duration",
        new_callable=PropertyMock,
        return_value=datetime.timedelta(hours=1),
    )
    def test_creates_new_contestant_with_derived_schedule_and_moves_positions(
        self, _mock_flight_duration, mock_recalculate, *args
    ):
        from display.models.contestant_utility_models import ContestantReceivedPosition

        old_pk = self.contestant.pk
        Contestant.objects.filter(pk=old_pk).update(flight_mode=FLIGHT_MODE_SIMULATOR, is_test_flight=True)
        position_time = self.navigation_task.start_time + datetime.timedelta(minutes=5)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant, time=position_time, latitude=60.0, longitude=11.0
        )
        starting_point_time = self.navigation_task.start_time + datetime.timedelta(hours=3)

        response = self.client.post(
            self.url, data={"starting_point_time": starting_point_time.isoformat()}, format="json"
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(Contestant.objects.filter(pk=old_pk).exists())
        new_pk = response.data["id"]
        self.assertNotEqual(new_pk, old_pk)

        new_contestant = Contestant.objects.get(pk=new_pk)
        self.assertEqual(new_contestant.contestant_number, 1)
        # The flight's own minutes to the starting point (8), not the task's, and kept on the replacement
        self.assertEqual(new_contestant.takeoff_time, starting_point_time - datetime.timedelta(minutes=8))
        self.assertEqual(
            new_contestant.tracker_start_time, new_contestant.takeoff_time - datetime.timedelta(minutes=10)
        )
        self.assertEqual(new_contestant.minutes_to_starting_point, 8)
        # The finish is stored rounded up to the second (the task's start time has fractional seconds)
        self.assertEqual(
            new_contestant.finished_by_time,
            tracking_window.whole_seconds_up(starting_point_time + datetime.timedelta(hours=1)),
        )
        self.assertEqual(new_contestant.contestantreceivedposition_set.count(), 1)
        self.assertEqual(new_contestant.contestantreceivedposition_set.first().time, position_time)
        # Replayed from the flight's own stored positions, moved to the replacement
        mock_recalculate.delay.assert_called_once_with(new_pk)
        # What the pilot declared goes along
        self.assertEqual(new_contestant.flight_mode, FLIGHT_MODE_SIMULATOR)
        self.assertTrue(new_contestant.is_test_flight)

    @patch("display.viewsets.recalculate_existing_positions")
    def test_the_unchanged_starting_point_time_keeps_the_flight_s_window(self, mock_recalculate, *args):
        # The time the dialog opens with, sent back to the millisecond: the flight is only scored again
        self._store_a_position()
        original = Contestant.objects.get(pk=self.contestant.pk)
        starting_point_time = original.takeoff_time + datetime.timedelta(minutes=8)
        iso = starting_point_time.isoformat(timespec="milliseconds")

        response = self.client.post(self.url, data={"starting_point_time": iso}, format="json")

        self.assertEqual(response.status_code, 201, response.content)
        new_contestant = Contestant.objects.get(pk=response.data["id"])
        self.assertEqual(new_contestant.takeoff_time, original.takeoff_time)
        self.assertEqual(new_contestant.tracker_start_time, original.tracker_start_time)
        self.assertEqual(new_contestant.finished_by_time, original.finished_by_time)
        self.assertEqual(new_contestant.minutes_to_starting_point, 8)
        mock_recalculate.delay.assert_called_once_with(new_contestant.pk)

    @patch("display.viewsets.recalculate_existing_positions")
    @patch(
        "display.models.contestant.Contestant.flight_duration",
        new_callable=PropertyMock,
        return_value=datetime.timedelta(hours=1),
    )
    def test_refuses_without_stored_positions_or_upload_and_changes_nothing(
        self, _mock_flight_duration, mock_recalculate, *args
    ):
        starting_point_time = self.navigation_task.start_time + datetime.timedelta(hours=3)

        response = self.client.post(
            self.url, data={"starting_point_time": starting_point_time.isoformat()}, format="json"
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("Nothing was changed", response.json()["detail"])
        self.assertEqual(
            [self.contestant.pk],
            list(Contestant.objects.filter(navigation_task=self.navigation_task).values_list("pk", flat=True)),
        )
        mock_recalculate.delay.assert_not_called()

    def _store_a_position(self):
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant, time=self.navigation_task.start_time, latitude=60.0, longitude=11.0
        )

    def test_requires_starting_point_time(self, *args):
        response = self.client.post(self.url, data={}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Contestant.objects.filter(pk=self.contestant.pk).exists())

    @patch("display.viewsets.recalculate_existing_positions")
    @patch(
        "display.models.contestant.Contestant.flight_duration",
        new_callable=PropertyMock,
        return_value=datetime.timedelta(hours=1),
    )
    def test_deleting_old_contestant_clears_its_team_test_score(self, _mock_flight_duration, mock_recalculate, *args):
        # recalculate_with_start_time deletes the old contestant (a new one, with a new pk,
        # takes over its positions/track) - before the pre_delete(Contestant) signal added for
        # deleting a contestant outright, this was actually the worst case of that bug: the old
        # contestant's score for this navigation task's TaskTest would survive forever as an
        # orphan, since nothing about "replace this contestant" ever touched TeamTestScore.
        self._store_a_position()
        team = self.contestant.team
        self.contestant.contestanttrack.update_score(77)
        task_test = self.navigation_task.tasktest
        self.assertEqual(TeamTestScore.objects.get(task_test=task_test, team=team).points, 77)
        self.assertEqual(TaskSummary.objects.get(task=task_test.task, team=team).points, 77)
        self.assertEqual(ContestSummary.objects.get(contest=self.contest, team=team).points, 77)

        starting_point_time = self.navigation_task.start_time + datetime.timedelta(hours=3)
        response = self.client.post(
            self.url, data={"starting_point_time": starting_point_time.isoformat()}, format="json"
        )

        self.assertEqual(response.status_code, 201, response.content)
        # The replacement holds the flight's positions, so it counts as flown: the team's row is rebuilt from its (not
        # yet recalculated) score instead of being deleted (clear_team_test_score_on_contestant_delete). Either way the
        # old 77 must not survive.
        self.assertFalse(TeamTestScore.objects.filter(task_test=task_test, team=team).exclude(points=0).exists())
        self.assertEqual(TaskSummary.objects.get(task=task_test.task, team=team).points, 0)
        self.assertEqual(ContestSummary.objects.get(contest=self.contest, team=team).points, 0)
