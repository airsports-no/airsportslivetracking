from unittest.mock import patch
import datetime

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITestCase

from display.contestant_scheduling.schedule_contestants import ScheduleResult
from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.default_scorecards.create_scorecards import create_scorecards
from display.models import Contest, NavigationTask, EditableRoute, ContestTeam, Crew, Person, Team, Aeroplane, Contestant
from display.utilities.task_types import CONTRACT_NAVIGATION_TIME_CONTROLS
from rest_framework.exceptions import ValidationError as DRFValidationError
from utilities.mock_utilities import TraccarMock


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestCapacityViewsetIntegration(APITestCase):
    def setUp(self):
        create_scorecards()
        self.user = get_user_model().objects.create(email="owner@example.com")
        self.client.force_login(self.user)
        self.contest = Contest.objects.create(
            name="Integration Contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime(2026, 4, 1, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 4, 1, 17, 0, tzinfo=datetime.timezone.utc),
            location="60.0,11.0",
        )
        self.contest.make_public()
        self.contest.created_by = self.user
        self.contest.save(update_fields=["created_by"])
        assign_perm("view_contest", self.user, self.contest)
        assign_perm("change_contest", self.user, self.contest)
        self.person = Person.objects.create(first_name="Pilot", last_name="One", email=self.user.email)
        self.team = Team.objects.create(
            crew=Crew.objects.create(member1=self.person),
            aeroplane=Aeroplane.objects.create(registration="LN-INT"),
        )
        self.contest_team = ContestTeam.objects.create(contest=self.contest, team=self.team)
        self.scorecard = get_default_scorecard()
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Test", file.readlines()[1:])
            self.route = editable_route.create_precision_route(True, self.scorecard)
        self.navigation_task = NavigationTask.create(
            name="Integration Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=self.route,
            start_time="2026-04-01T09:00:00+00:00",
            finish_time="2026-04-01T17:00:00+00:00",
            allow_self_management=True,
        )
        self.editable_route = EditableRoute.objects.create(
            name="Integration contract primitives",
            route={
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "properties": {"featureType": "route_path"}, "geometry": {"type": "LineString", "coordinates": [[11.0, 60.0], [11.1, 60.1]]}},
                    {"type": "Feature", "properties": {"id": "cat-1", "name": "A", "pointType": "tp", "featureType": "catalogue_turnpoint"}, "geometry": {"type": "Point", "coordinates": [11.2, 60.2]}},
                    {"type": "Feature", "properties": {"id": "cat-2", "name": "MP", "pointType": "tp", "featureType": "catalogue_turnpoint"}, "geometry": {"type": "Point", "coordinates": [11.25, 60.25]}},
                    {"type": "Feature", "properties": {"id": "cat-3", "name": "C", "pointType": "tp", "featureType": "catalogue_turnpoint"}, "geometry": {"type": "Point", "coordinates": [11.35, 60.35]}},
                ],
            },
        )
        self.navigation_task.is_public = True
        self.navigation_task.save()

    @patch("display.viewsets.assert_can_register_team")
    def test_signup_no_longer_calls_capacity_guard(self, mock_guard, *_args):
        url = reverse("contests-signup", kwargs={"pk": self.contest.id})
        response = self.client.post(
            url,
            {
                "club_name": "Club",
                "aircraft_registration": "LN-INT",
                "airspeed": 70,
                "copilot_id": None,
            },
            format="json",
        )

        self.assertNotEqual(status.HTTP_500_INTERNAL_SERVER_ERROR, response.status_code)
        mock_guard.assert_not_called()

    @patch("display.viewsets.scheduling_capacity_preview")
    def test_schedule_capacity_preview_endpoint_returns_authoritative_preview(self, mock_preview, *_args):
        mock_preview.return_value = {
            "contestant_limit": 2,
            "reserved_before_count": 1,
            "reserved_after_count": 3,
            "additional_selected_count": 2,
            "remaining_before_count": 1,
            "remaining_after_count": 0,
            "would_exceed": True,
        }
        url = reverse(
            "navigationtasks-schedule-capacity-preview",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        response = self.client.get(
            url,
            {
                "contest_teams": str(self.contest_team.pk),
                "first_takeoff_time": "2026-04-01T10:00:00Z",
            },
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code)
        self.assertEqual(True, response.data["would_exceed"])
        self.assertEqual(3, response.data["reserved_after_count"])

    def test_schedule_capacity_preview_rejects_foreign_contest_team_ids(self, *_args):
        other_contest = Contest.objects.create(
            name="Other Contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime(2026, 4, 2, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 4, 2, 17, 0, tzinfo=datetime.timezone.utc),
            location="61.0,12.0",
            created_by=self.user,
        )
        other_contest.make_public()
        assign_perm("view_contest", self.user, other_contest)
        assign_perm("change_contest", self.user, other_contest)
        other_person = Person.objects.create(first_name="Pilot", last_name="Two", email="pilot-two@example.com")
        other_team = Team.objects.create(
            crew=Crew.objects.create(member1=other_person),
            aeroplane=Aeroplane.objects.create(registration="LN-OTH"),
        )
        foreign_contest_team = ContestTeam.objects.create(contest=other_contest, team=other_team)
        url = reverse(
            "navigationtasks-schedule-capacity-preview",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.get(
            url,
            {
                "contest_teams": str(foreign_contest_team.pk),
                "first_takeoff_time": "2026-04-01T10:00:00Z",
            },
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(
            "One or more selected contest teams do not belong to this contest.",
            response.data[0],
        )

    def test_schedule_capacity_preview_rejects_malformed_contest_team_ids(self, *_args):
        url = reverse(
            "navigationtasks-schedule-capacity-preview",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.get(
            url,
            {
                "contest_teams": f"{self.contest_team.pk},abc",
                "first_takeoff_time": "2026-04-01T10:00:00Z",
            },
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(
            "contest_teams must be a comma-separated list of integer ContestTeam IDs.",
            response.data["contest_teams"][0],
        )

    def test_schedule_capacity_preview_rejects_invalid_first_takeoff_time(self, *_args):
        url = reverse(
            "navigationtasks-schedule-capacity-preview",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.get(
            url,
            {
                "contest_teams": str(self.contest_team.pk),
                "first_takeoff_time": "not-a-datetime",
            },
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn("Unknown string format", response.data["first_takeoff_time"][0])

    @patch("display.viewsets.scheduling_capacity_preview")
    def test_schedule_capacity_preview_deduplicates_repeated_contest_team_ids(self, mock_preview, *_args):
        mock_preview.return_value = {
            "contestant_limit": 2,
            "reserved_before_count": 1,
            "reserved_after_count": 2,
            "additional_selected_count": 1,
            "remaining_before_count": 1,
            "remaining_after_count": 0,
            "would_exceed": False,
        }
        url = reverse(
            "navigationtasks-schedule-capacity-preview",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.get(
            url,
            {
                "contest_teams": f"{self.contest_team.pk},{self.contest_team.pk}",
                "first_takeoff_time": "2026-04-01T10:00:00Z",
            },
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code)
        mock_preview.assert_called_once_with(
            self.navigation_task,
            [self.contest_team.pk],
            first_takeoff_time=datetime.datetime(2026, 4, 1, 10, 0, tzinfo=datetime.timezone.utc),
        )

    @patch("display.viewsets.scheduling_capacity_preview")
    @patch("display.viewsets.run_schedule")
    @patch("display.permissions.NavigationTaskContestPermissions.has_object_permission", return_value=True)
    def test_schedule_contestants_hides_unexpected_exception_details(self, _mock_permission, mock_schedule, mock_preview, *_args):
        mock_preview.return_value = {
            "contestant_limit": 2,
            "reserved_before_count": 1,
            "reserved_after_count": 1,
            "additional_selected_count": 0,
            "remaining_before_count": 1,
            "remaining_after_count": 1,
            "would_exceed": False,
        }
        mock_schedule.side_effect = RuntimeError("secret internal details")
        self.navigation_task.make_public()
        self.navigation_task.save(update_fields=["is_public"])
        url = reverse(
            "navigationtasks-schedule-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.post(
            url,
            {
                "contest_teams": [self.contest_team.pk],
                "first_takeoff_time": "2026-04-01T10:00:00Z",
                "next_takeoff_time": "2026-04-01T10:00:00Z",
            },
            format="json",
        )

        self.assertEqual(status.HTTP_500_INTERNAL_SERVER_ERROR, response.status_code)
        self.assertEqual(
            "Scheduling failed due to an internal error. Please try again or contact support.",
            response.data["error"],
        )

    @patch("display.viewsets.scheduling_capacity_preview")
    @patch("display.viewsets.run_schedule")
    @patch("display.permissions.NavigationTaskContestPermissions.has_object_permission", return_value=True)
    def test_schedule_contestants_rejects_implausible_first_takeoff_time(
        self, _mock_permission, mock_schedule, mock_preview, *_args
    ):
        # Regression test for Sentry PYTHON-DJANGO-1F: a native <input type="datetime-local">
        # widget silently zero-pads an incompletely-typed year sub-field (typing "26" and
        # clicking away commits "0026", not "2026") with no client-side validation.
        # dateutil.parser.parse happily accepted that string server-side and the resulting
        # year-26 takeoff time flowed straight into a contestant's schedule and compiled gate
        # times, which later crashed the navigation task detail API for every viewer.
        mock_preview.return_value = {
            "contestant_limit": 2,
            "reserved_before_count": 1,
            "reserved_after_count": 1,
            "additional_selected_count": 0,
            "remaining_before_count": 1,
            "remaining_after_count": 1,
            "would_exceed": False,
        }
        self.navigation_task.make_public()
        self.navigation_task.save(update_fields=["is_public"])
        url = reverse(
            "navigationtasks-schedule-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.post(
            url,
            {
                "contest_teams": [self.contest_team.pk],
                "first_takeoff_time": "0026-04-01T10:00:00Z",
                "next_takeoff_time": "2026-04-01T10:00:00Z",
            },
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        mock_schedule.assert_not_called()

    @patch("display.viewsets.scheduling_capacity_preview")
    @patch("display.viewsets.run_schedule")
    @patch("display.permissions.NavigationTaskContestPermissions.has_object_permission", return_value=True)
    def test_schedule_contestants_deduplicates_repeated_contest_team_ids(self, _mock_permission, mock_schedule, mock_preview, *_args):
        mock_preview.return_value = {
            "contestant_limit": 2,
            "reserved_before_count": 1,
            "reserved_after_count": 1,
            "additional_selected_count": 0,
            "remaining_before_count": 1,
            "remaining_after_count": 1,
            "would_exceed": False,
        }
        mock_schedule.return_value = ScheduleResult(True, [], [], ["ok"])
        self.navigation_task.make_public()
        self.navigation_task.save(update_fields=["is_public"])
        url = reverse(
            "navigationtasks-schedule-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

        response = self.client.post(
            url,
            {
                "contest_teams": [self.contest_team.pk, self.contest_team.pk],
                "first_takeoff_time": "2026-04-01T10:00:00Z",
                "next_takeoff_time": "2026-04-01T10:00:00Z",
            },
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code)
        mock_preview.assert_called_once_with(
            self.navigation_task,
            [self.contest_team.pk],
            first_takeoff_time=datetime.datetime(2026, 4, 1, 10, 0, tzinfo=datetime.timezone.utc),
        )
        mock_schedule.assert_called_once()
        self.assertEqual([self.contest_team.pk], mock_schedule.call_args.kwargs["contest_teams_pks"])

    @patch("display.viewsets._assert_can_reserve_task_slot")
    @patch("display.viewsets.assert_can_self_register_contestant")
    def test_self_registration_calls_capacity_guard(self, mock_guard, mock_task_guard, *_args):
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        response = self.client.put(
            url,
            {
                "starting_point_time": "2026-04-01T10:00:00Z",
                "contest_team": self.contest_team.pk,
                "adaptive_start": False,
                "wind_speed": 5,
                "wind_direction": 170,
                "flight_mode": "real",
            },
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        mock_guard.assert_called_once()
        mock_task_guard.assert_not_called()

    def test_self_registration_persists_contract_declaration_payload(self, *_args):
        self.navigation_task.task_subtype = CONTRACT_NAVIGATION_TIME_CONTROLS
        self.navigation_task.task_config = {"contract_time_seconds": 600}
        self.navigation_task.editable_route = self.editable_route
        self.navigation_task.save(update_fields=["task_subtype", "task_config", "editable_route"])

        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        response = self.client.put(
            url,
            {
                "starting_point_time": "2026-04-01T10:00:00Z",
                "contest_team": self.contest_team.pk,
                "adaptive_start": False,
                "wind_speed": 5,
                "wind_direction": 170,
                "flight_mode": "real",
                "declaration_payload": {
                    "declared_before_mp": ["A"],
                    "declared_after_mp": ["C"],
                    "declared_t_seconds": 600,
                },
            },
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        contestant = Contestant.objects.get(navigation_task=self.navigation_task, team=self.team)
        self.assertEqual(
            contestant.contestanttaskconfiguration.declaration_payload,
            {"declared_sequence": ["A", "MP", "C", "FP"], "declared_t_seconds": 600},
        )

    @patch("display.viewsets._assert_can_reserve_task_slot")
    def test_contestant_update_via_non_nested_route_still_calls_capacity_guard(self, mock_guard, *_args):
        """Regression test: PATCHing a contestant via the non-nested
        /api/v1/contestant/<pk>/ route (rather than the nested
        .../navigationtasks/<pk>/contestants/<id>/ route, which has no
        navigationtask_pk URL kwarg to populate serializer context) must
        still invoke the guest-pilot capacity guard when the team is
        reassigned."""
        contestant = Contestant.objects.create(
            navigation_task=self.navigation_task,
            team=self.team,
            takeoff_time=datetime.datetime(2026, 4, 1, 10, 0, tzinfo=datetime.timezone.utc),
            finished_by_time=datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.timezone.utc),
            tracker_start_time=datetime.datetime(2026, 4, 1, 9, 30, tzinfo=datetime.timezone.utc),
            tracker_device_id="capacity-update-test",
            contestant_number=1,
            minutes_to_starting_point=6,
            air_speed=70,
            wind_direction=160,
            wind_speed=0,
        )
        other_person = Person.objects.create(
            first_name="Pilot", last_name="Two", email="capacity-update-two@example.com"
        )
        other_team = Team.objects.create(
            crew=Crew.objects.create(member1=other_person),
            aeroplane=Aeroplane.objects.create(registration="LN-CU2"),
        )
        url = reverse("all-contestants-detail", kwargs={"pk": contestant.pk})

        # PUT (not PATCH) so ContestantViewSet.get_serializer_class() resolves
        # to ContestantSerialiser (action "update"), whose team field is a
        # plain PrimaryKeyRelatedField - PATCH instead resolves to
        # ContestantNestedTeamSerialiserWithContestantTrack (action
        # "partial_update"), which expects a full nested team representation.
        response = self.client.put(
            url,
            {
                "team": other_team.pk,
                "takeoff_time": "2026-04-01T10:00:00Z",
                "finished_by_time": "2026-04-01T12:00:00Z",
                "tracker_start_time": "2026-04-01T09:30:00Z",
                "tracker_device_id": "capacity-update-test",
                "contestant_number": 1,
                "minutes_to_starting_point": 6,
                "air_speed": 70,
                "wind_direction": 160,
                "wind_speed": 0,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.data)
        mock_guard.assert_called_once()
