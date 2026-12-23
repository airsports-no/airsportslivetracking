"""
The API routes nested under a contest (contests/<contest_pk>/...) check the permissions on the contest of the URL. Every
child object they load (a navigation task, a contestant, a registration, a test) must therefore belong to that contest,
whether its id comes from the URL or from the request body. A manager of contest A acting through A's URL on contest B's
objects gets a 404 (an object of the URL) or a 400 (an id in the body), and B's data stays as it was.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITestCase

from display.default_scorecards.create_scorecards import create_scorecards
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestTeam,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Scorecard,
    Task,
    TaskTest,
    Team,
)
from utilities.mock_utilities import TraccarMock

START = datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc)
FINISH = datetime.datetime(2026, 8, 1, 17, 0, tzinfo=datetime.timezone.utc)


def _contestant_times(contestant_number: int) -> dict:
    return {
        "contestant_number": contestant_number,
        "takeoff_time": "2026-08-01T09:55:00Z",
        "adaptive_start": False,
        "tracker_start_time": "2026-08-01T09:45:00Z",
        "finished_by_time": "2026-08-01T11:30:00Z",
        "minutes_to_starting_point": 5,
        "air_speed": 70,
        "wind_direction": 0,
        "wind_speed": 0,
        "gate_times": {},
    }


def _nested_team(registration: str, email: str) -> dict:
    return {
        "aeroplane": {"registration": registration},
        "crew": {"member1": {"first_name": "Nested", "last_name": "Pilot", "email": email}},
        "country": "NO",
    }


@override_settings(ACCESS_ENFORCEMENT_MODE="audit")
@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestNestedContestScope(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *_args):
        create_scorecards()
        self.scorecard = Scorecard.get_originals().get(shortcut_name="FAI Precision")
        self.manager_a = get_user_model().objects.create(email="scope-manager-a@example.com")
        self.manager_b = get_user_model().objects.create(email="scope-manager-b@example.com")
        self.contest_a, self.task_a = self._contest_with_task("Scope contest A", self.manager_a)
        self.contest_b, self.task_b = self._contest_with_task("Scope contest B", self.manager_b)
        self.team_a = self._team("LN-SCA", "scope-pilot-a@example.com")
        self.team_b = self._team("LN-SCB", "scope-pilot-b@example.com")
        self.contest_team_a = ContestTeam.objects.create(contest=self.contest_a, team=self.team_a, air_speed=70)
        self.contest_team_b = ContestTeam.objects.create(contest=self.contest_b, team=self.team_b, air_speed=70)
        self.contestant_b = Contestant.objects.create(
            navigation_task=self.task_b,
            team=self.team_b,
            contestant_number=7,
            takeoff_time=START + datetime.timedelta(hours=1),
            tracker_start_time=START + datetime.timedelta(minutes=50),
            finished_by_time=START + datetime.timedelta(hours=3),
            minutes_to_starting_point=5,
            air_speed=70,
            wind_speed=0,
            wind_direction=0,
            tracker_device_id="scope-tracker-b",
        )
        self.client.force_login(self.manager_a)

    def _contest_with_task(self, name: str, manager) -> tuple[Contest, NavigationTask]:
        contest = Contest.objects.create(
            name=name,
            time_zone="Europe/Oslo",
            start_time=START,
            finish_time=FINISH,
            location="60.0,11.0",
            created_by=manager,
        )
        for permission in ("view_contest", "change_contest", "delete_contest"):
            assign_perm(permission, manager, contest)
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv(f"{name} route", file.readlines()[1:])
        route = editable_route.create_precision_route(True, self.scorecard)
        task = NavigationTask.create(
            name=f"{name} task",
            contest=contest,
            route=route,
            original_scorecard=self.scorecard,
            start_time=START,
            finish_time=FINISH,
        )
        return contest, task

    @staticmethod
    def _team(registration: str, email: str) -> Team:
        # A registration needs a pilot who has a user (ContestTeamSerialiser.validate_team)
        get_user_model().objects.create(email=email)
        return Team.objects.create(
            crew=Crew.objects.create(member1=Person.objects.create(first_name="Scope", last_name="Pilot", email=email)),
            aeroplane=Aeroplane.objects.create(registration=registration),
        )

    def _contestants_url(self, name: str, contest, task, **kwargs) -> str:
        return reverse(name, kwargs={"contest_pk": contest.pk, "navigationtask_pk": task.pk, **kwargs})

    def _assert_task_b_unchanged(self):
        self.assertEqual([self.contestant_b.pk], list(self.task_b.contestant_set.values_list("pk", flat=True)))
        self.contestant_b.refresh_from_db()
        self.assertEqual(70, self.contestant_b.air_speed)
        self.assertEqual(self.task_b.pk, self.contestant_b.navigation_task_id)

    # Contestants: a task of another contest in the URL

    def test_create_contestant_in_task_of_other_contest_is_404(self, *_args):
        response = self.client.post(
            self._contestants_url("contestants-list", self.contest_a, self.task_b),
            {"team": self.team_a.pk, **_contestant_times(1)},
            format="json",
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self._assert_task_b_unchanged()

    def test_create_with_team_in_task_of_other_contest_is_404(self, *_args):
        response = self.client.post(
            self._contestants_url("contestants-create-with-team", self.contest_a, self.task_b),
            {"team": _nested_team("LN-SCX", "scope-nested@example.com"), **_contestant_times(1)},
            format="json",
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self._assert_task_b_unchanged()
        self.assertFalse(Person.objects.filter(email="scope-nested@example.com").exists())

    def test_create_contestant_teamid_in_task_of_other_contest_is_404(self, *_args):
        response = self.client.post(
            self._contestants_url("contestantsteamid-list", self.contest_a, self.task_b),
            {"team": self.team_a.pk, **_contestant_times(1)},
            format="json",
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self._assert_task_b_unchanged()

    def test_list_contestants_of_task_of_other_contest_is_empty(self, *_args):
        # A read is narrowed, not refused: the same answer as for a task the caller may not see
        for name in ("contestants-list", "contestantsteamid-list"):
            response = self.client.get(self._contestants_url(name, self.contest_a, self.task_b))
            self.assertEqual(status.HTTP_200_OK, response.status_code, (name, response.content))
            self.assertEqual([], response.json())

    def test_list_does_not_tell_an_anonymous_caller_whether_a_private_task_exists(self, *_args):
        Contest.objects.filter(pk__in=[self.contest_a.pk, self.contest_b.pk]).update(is_public=False)
        NavigationTask.objects.filter(pk__in=[self.task_a.pk, self.task_b.pk]).update(is_public=False)
        self.client.logout()
        missing_task_pk = NavigationTask.objects.order_by("-pk").first().pk + 1000
        for name in ("contestants-list", "contestantsteamid-list"):
            answers = []
            for contest, task_pk in (
                (self.contest_b, self.task_b.pk),  # the private task of the contest
                (self.contest_a, self.task_b.pk),  # a task of another contest
                (self.contest_a, missing_task_pk),  # no such task
            ):
                response = self.client.get(
                    reverse(name, kwargs={"contest_pk": contest.pk, "navigationtask_pk": task_pk})
                )
                answers.append((response.status_code, response.json()))
            self.assertEqual([(status.HTTP_200_OK, [])] * 3, answers, name)

    def test_contestant_of_other_contest_through_own_url_is_404(self, *_args):
        for contest, task in ((self.contest_a, self.task_b), (self.contest_a, self.task_a)):
            detail = self._contestants_url("contestants-detail", contest, task, pk=self.contestant_b.pk)
            self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.get(detail).status_code)
            response = self.client.patch(detail, {"air_speed": 99}, format="json")
            self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
            self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.delete(detail).status_code)
            response = self.client.patch(
                self._contestants_url("contestantsteamid-detail", contest, task, pk=self.contestant_b.pk),
                {"air_speed": 99},
                format="json",
            )
            self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self._assert_task_b_unchanged()

    def _observation_photos_status(self, contest, task) -> int:
        url = self._contestants_url("contestants-observation-photos", contest, task, pk=self.contestant_b.pk)
        return self.client.get(url).status_code

    def test_photo_choice_is_refused_alike_in_and_out_of_scope_for_others(self, *_args):
        # Somebody who may not act on the flight gets the same 403 whatever the URL, so it tells nothing about it
        stranger = get_user_model().objects.create(email="scope-stranger@example.com")
        urls = ((self.contest_b, self.task_b), (self.contest_a, self.task_b), (self.contest_a, self.task_a))
        for user in (self.manager_a, stranger):
            self.client.force_login(user)
            self.assertEqual(
                [status.HTTP_403_FORBIDDEN] * 3, [self._observation_photos_status(*url) for url in urls], user.email
            )

    def test_photo_choice_for_the_crew_and_the_manager_only_through_the_flights_own_url(self, *_args):
        crew = get_user_model().objects.get(email="scope-pilot-b@example.com")
        for user in (crew, self.manager_b):
            self.client.force_login(user)
            self.assertEqual(status.HTTP_200_OK, self._observation_photos_status(self.contest_b, self.task_b))
            response = self.client.get(
                reverse("all-contestants-observation-photos", kwargs={"pk": self.contestant_b.pk})
            )
            self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
            self.assertEqual(status.HTTP_404_NOT_FOUND, self._observation_photos_status(self.contest_a, self.task_a))
            self.assertEqual(status.HTTP_404_NOT_FOUND, self._observation_photos_status(self.contest_a, self.task_b))

    def test_photo_observation_registration_in_task_of_other_contest_is_404(self, *_args):
        # A write by a manager of the URL's contest
        url = self._contestants_url(
            "contestants-photo-observations", self.contest_a, self.task_b, pk=self.contestant_b.pk
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.post(url, {}, format="json").status_code)
        self.assertFalse(self.contestant_b.photo_observations.exists())

    def test_manager_of_the_other_contest_is_still_refused_with_403(self, *_args):
        # Somebody who manages neither contest of the URL is refused as before, before any lookup of the task
        self.client.force_login(self.manager_b)
        response = self.client.post(
            self._contestants_url("contestants-list", self.contest_a, self.task_a),
            {"team": self.team_b.pk, **_contestant_times(1)},
            format="json",
        )
        self.assertEqual(status.HTTP_403_FORBIDDEN, response.status_code, response.content)
        self.assertFalse(self.task_a.contestant_set.exists())

    # Contestants: the legitimate paths still work

    def test_create_contestant_in_own_task(self, *_args):
        response = self.client.post(
            self._contestants_url("contestants-list", self.contest_a, self.task_a),
            {"team": self.team_a.pk, **_contestant_times(1)},
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(self.task_a.contestant_set.filter(team=self.team_a).exists())

    def test_create_with_team_in_own_task(self, *_args):
        response = self.client.post(
            self._contestants_url("contestants-create-with-team", self.contest_a, self.task_a),
            {"team": _nested_team("LN-SCY", "scope-own-nested@example.com"), **_contestant_times(2)},
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        self.assertTrue(
            self.task_a.contestant_set.filter(team__crew__member1__email="scope-own-nested@example.com").exists()
        )

    def test_create_contestant_teamid_in_own_task(self, *_args):
        response = self.client.post(
            self._contestants_url("contestantsteamid-list", self.contest_a, self.task_a),
            {"team": self.team_a.pk, **_contestant_times(3)},
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        self.assertTrue(self.task_a.contestant_set.filter(team=self.team_a).exists())

    def test_manager_of_b_reads_and_changes_own_contestant(self, *_args):
        self.client.force_login(self.manager_b)
        detail = self._contestants_url("contestants-detail", self.contest_b, self.task_b, pk=self.contestant_b.pk)
        self.assertEqual(status.HTTP_200_OK, self.client.get(detail).status_code)
        listed = self.client.get(self._contestants_url("contestants-list", self.contest_b, self.task_b))
        self.assertEqual(status.HTTP_200_OK, listed.status_code)
        self.assertEqual([self.contestant_b.pk], [item["id"] for item in listed.json()])
        response = self.client.patch(detail, {"air_speed": 80}, format="json")
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.contestant_b.refresh_from_db()
        self.assertEqual(80, self.contestant_b.air_speed)

    def test_top_level_contestant_route_is_unchanged(self, *_args):
        self.client.force_login(self.manager_b)
        response = self.client.get(reverse("all-contestants-detail", kwargs={"pk": self.contestant_b.pk}))
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)

    # Contest teams: the contest in the body

    def test_create_contest_team_in_other_contest_through_body_is_refused(self, *_args):
        other_team = self._team("LN-SCZ", "scope-pilot-z@example.com")
        response = self.client.post(
            reverse("contestteams-list", kwargs={"contest_pk": self.contest_a.pk}),
            {"team": other_team.pk, "contest": self.contest_b.pk, "air_speed": 70},
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("contest", response.json())
        self.assertFalse(ContestTeam.objects.filter(team=other_team).exists())
        self.assertEqual([self.contest_team_b.pk], list(self.contest_b.contestteam_set.values_list("pk", flat=True)))

    def test_move_contest_team_to_other_contest_through_body_is_refused(self, *_args):
        url = reverse("contestteams-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": self.contest_team_a.pk})
        for method in (self.client.put, self.client.patch):
            response = method(
                url, {"team": self.team_a.pk, "contest": self.contest_b.pk, "air_speed": 70}, format="json"
            )
            self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
            self.assertIn("contest", response.json())
        self.contest_team_a.refresh_from_db()
        self.assertEqual(self.contest_a.pk, self.contest_team_a.contest_id)
        self.assertEqual([self.contest_team_b.pk], list(self.contest_b.contestteam_set.values_list("pk", flat=True)))

    def test_contest_team_of_other_contest_through_own_url_is_404(self, *_args):
        url = reverse("contestteams-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": self.contest_team_b.pk})
        response = self.client.patch(url, {"air_speed": 99}, format="json")
        self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.delete(url).status_code)
        self.contest_team_b.refresh_from_db()
        self.assertEqual(70, self.contest_team_b.air_speed)

    def test_contest_team_in_own_contest(self, *_args):
        other_team = self._team("LN-SCW", "scope-pilot-w@example.com")
        response = self.client.post(
            reverse("contestteams-list", kwargs={"contest_pk": self.contest_a.pk}),
            {"team": other_team.pk, "contest": self.contest_a.pk, "air_speed": 70},
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        response = self.client.patch(
            reverse("contestteams-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": response.json()["id"]}),
            {"air_speed": 85},
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(85, ContestTeam.objects.get(contest=self.contest_a, team=other_team).air_speed)

    # Task tests: the navigation task in the body

    def test_task_test_linked_to_navigation_task_of_other_contest_is_refused(self, *_args):
        TaskTest.objects.filter(navigation_task=self.task_b).update(navigation_task=None)
        task_a = Task.objects.create(contest=self.contest_a, name="Scope results task", heading="Scope")
        url = reverse("tasktests-list", kwargs={"contest_pk": self.contest_a.pk})
        response = self.client.post(
            url,
            {"task": task_a.pk, "name": "Linked", "heading": "Linked", "navigation_task": self.task_b.pk},
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("navigation task does not belong to this contest", response.content.decode())
        self.assertFalse(TaskTest.objects.filter(navigation_task=self.task_b).exists())
        # Moving an existing test of A onto B's task is refused too
        response = self.client.post(url, {"task": task_a.pk, "name": "Plain", "heading": "Plain"}, format="json")
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        test_id = response.json()["id"]
        response = self.client.patch(
            reverse("tasktests-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": test_id}),
            {"navigation_task": self.task_b.pk},
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("navigation task does not belong to this contest", response.content.decode())
        self.assertFalse(TaskTest.objects.filter(navigation_task=self.task_b).exists())
        response = self.client.patch(
            reverse("tasktests-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": test_id}),
            {"weight": 2},
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)

    # Navigation tasks: already narrowed to the contest of the URL; kept that way

    def test_navigation_task_of_other_contest_through_own_url_is_404(self, *_args):
        url = reverse("navigationtasks-detail", kwargs={"contest_pk": self.contest_a.pk, "pk": self.task_b.pk})
        self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.get(url).status_code)
        self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.delete(url).status_code)
        action = reverse(
            "navigationtasks-remove-contestants", kwargs={"contest_pk": self.contest_a.pk, "pk": self.task_b.pk}
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, self.client.post(action).status_code)
        self.assertTrue(NavigationTask.objects.filter(pk=self.task_b.pk).exists())
        self._assert_task_b_unchanged()

    def test_quick_add_with_contest_team_of_other_contest_is_404(self, *_args):
        response = self.client.post(
            reverse(
                "navigationtasks-quick-add-contestant", kwargs={"contest_pk": self.contest_a.pk, "pk": self.task_a.pk}
            ),
            {
                "contest_team": self.contest_team_b.pk,
                "starting_point_time": "2026-08-01T10:00:00Z",
                "adaptive_start": False,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code, response.content)
        self.assertFalse(self.task_a.contestant_set.exists())
