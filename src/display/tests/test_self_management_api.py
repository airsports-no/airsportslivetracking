import datetime

from unittest.mock import patch

import dateutil
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from guardian.shortcuts import assign_perm, remove_perm
from pprint import pprint
from rest_framework import status
from rest_framework.test import APITestCase, APITransactionTestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    NavigationTask,
    Contest,
    Crew,
    Person,
    Team,
    ContestTeam,
    Contestant,
    EditableRoute,
)
from utilities.mock_utilities import TraccarMock, allow_duplicate_person_emails


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContestantGatesCalculation(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        self.scorecard = get_default_scorecard()
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Test", file.readlines()[1:])
            self.route = editable_route.create_precision_route(True, self.scorecard)
        self.navigation_task_start_time = datetime.datetime(2020, 8, 1, 6, 0, 0).astimezone()
        # Self-booked flights must start inside the task's hours: the bookings of these tests are in 2021 and now-ish
        self.navigation_task_finish_time = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
        aeroplane = Aeroplane.objects.create(registration="LN-YDB")
        self.contest = Contest.objects.create(
            name="contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc),
            location="60, 11",
        )
        self.navigation_task = NavigationTask.create(
            name="NM navigation test",
            original_scorecard=self.scorecard,
            minutes_to_starting_point=5,
            minutes_to_landing=20,
            route=self.route,
            contest=self.contest,
            start_time=self.navigation_task_start_time,
            finish_time=self.navigation_task_finish_time,
            allow_self_management=True,
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="Mister", last_name="Pilot", email="objectpermissions")
        )
        self.team = Team.objects.create(crew=crew, aeroplane=aeroplane)
        self.contest_team = ContestTeam.objects.create(team=self.team, contest=self.contest, air_speed=70)

        self.user_owner = get_user_model().objects.create(email="objectpermissions")
        self.user_owner.user_permissions.add(
            Permission.objects.get(codename="add_contest"),
            Permission.objects.get(codename="change_contest"),
            Permission.objects.get(codename="delete_contest"),
        )
        assign_perm("add_contest", self.user_owner, self.contest)
        assign_perm("view_contest", self.user_owner, self.contest)
        assign_perm("change_contest", self.user_owner, self.contest)
        assign_perm("delete_contest", self.user_owner, self.contest)

        self.user_someone_else = get_user_model().objects.create(email="withpermissions")

    def test_self_management_signup(self, *args):
        self.client.force_login(user=self.user_owner)
        data = {
            "starting_point_time": "2021-05-13T09:00:00+01:00",
            "contest_team": self.contest_team.pk,
            "adaptive_start": True,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        print(url)
        print(data)
        result = self.client.put(url, data=data, format="json")
        print(result)
        print(result.content)
        self.assertEqual(result.status_code, status.HTTP_201_CREATED)
        self.assertEqual(1, Contestant.objects.all().count())
        contestant = Contestant.objects.first()
        self.assertTrue(contestant.adaptive_start)
        self.assertEqual(datetime.datetime(2021, 5, 13, 7, 0, tzinfo=datetime.timezone.utc), contestant.takeoff_time)
        self.assertEqual(
            datetime.datetime(2021, 5, 13, 10, 22, 52, tzinfo=datetime.timezone.utc), contestant.finished_by_time
        )

    def test_self_management_signup_without_permissions(self, *args):
        remove_perm("add_contest", self.user_owner, self.contest)
        remove_perm("view_contest", self.user_owner, self.contest)
        remove_perm("change_contest", self.user_owner, self.contest)
        remove_perm("delete_contest", self.user_owner, self.contest)

        self.client.force_login(user=self.user_owner)

        self.navigation_task.is_public = True
        self.navigation_task.save()
        self.contest.is_public = True
        self.contest.save()
        data = {
            "starting_point_time": "2021-05-13T09:00:00Z",
            "contest_team": self.contest_team.pk,
            "adaptive_start": False,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        print(url)
        print(data)
        result = self.client.put(url, data=data, format="json")
        print(result)
        print(result.content)
        self.assertEqual(result.status_code, status.HTTP_201_CREATED)
        self.assertEqual(1, Contestant.objects.all().count())
        contestant = Contestant.objects.first()
        self.assertEqual(datetime.datetime(2021, 5, 13, 8, 55, tzinfo=datetime.timezone.utc), contestant.takeoff_time)
        self.assertEqual(
            datetime.datetime(2021, 5, 13, 10, 22, 52, tzinfo=datetime.timezone.utc), contestant.finished_by_time
        )

    def _self_registration_data(self):
        return {
            "starting_point_time": "2021-05-13T09:00:00Z",
            "contest_team": self.contest_team.pk,
            "adaptive_start": False,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }

    def _self_registration_url(self):
        return reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

    def test_contest_audience_may_register_in_a_private_task(self, *args):
        # The contest and the task are private; a view grant alone (the audience, no management rights) is enough
        for permission in ("add_contest", "change_contest", "delete_contest"):
            remove_perm(permission, self.user_owner, self.contest)
        self.client.force_login(user=self.user_owner)
        result = self.client.put(self._self_registration_url(), data=self._self_registration_data(), format="json")
        self.assertEqual(result.status_code, status.HTTP_201_CREATED, result.content)
        self.assertEqual(1, Contestant.objects.all().count())

    def test_outsider_may_not_register_in_a_private_task(self, *args):
        for permission in ("add_contest", "view_contest", "change_contest", "delete_contest"):
            remove_perm(permission, self.user_owner, self.contest)
        self.client.force_login(user=self.user_owner)
        result = self.client.put(self._self_registration_url(), data=self._self_registration_data(), format="json")
        self.assertIn(result.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))
        self.assertEqual(0, Contestant.objects.all().count())

    def test_contest_audience_may_withdraw_from_a_private_contest(self, *args):
        for permission in ("add_contest", "change_contest", "delete_contest"):
            remove_perm(permission, self.user_owner, self.contest)
        self.client.force_login(user=self.user_owner)
        result = self.client.delete(reverse("contests-withdraw", kwargs={"pk": self.contest.id}))
        self.assertEqual(result.status_code, status.HTTP_204_NO_CONTENT, result.content)
        self.assertFalse(ContestTeam.objects.filter(pk=self.contest_team.pk).exists())

    def test_self_management_signup_not_available(self, *args):
        self.navigation_task.allow_self_management = False
        self.navigation_task.save()
        self.client.force_login(user=self.user_owner)
        data = {
            "starting_point_time": "2021-05-13T09:00:00Z",
            "contest_team": self.contest_team.pk,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        print(url)
        print(data)
        result = self.client.put(url, data=data, format="json")
        print(result)
        print(result.content)
        self.assertEqual(result.status_code, status.HTTP_403_FORBIDDEN)

    def test_self_management_signup_another_team(self, *args):
        self.navigation_task.is_public = True
        self.navigation_task.save()

        self.client.force_login(user=self.user_someone_else)
        data = {
            "starting_point_time": "2021-05-13T09:00:00Z",
            "contest_team": self.contest_team.pk,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        print(url)
        print(data)
        result = self.client.put(url, data=data, format="json")
        print(result)
        print(result.content)
        self.assertEqual(result.status_code, status.HTTP_404_NOT_FOUND)

    def test_self_management_signup_not_signed_in(self, *args):
        data = {
            "starting_point_time": "2021-05-13T09:00:00Z",
            "contest_team": self.contest_team.pk,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        print(url)
        print(data)
        result = self.client.put(url, data=data, format="json")
        print(result)
        print(result.content)
        self.assertEqual(result.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_my_participation(self, *args):
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Test", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        self.contest.finish_time = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
        self.contest.save()
        another_navigation_task = NavigationTask.create(
            name="no self management",
            original_scorecard=self.scorecard,
            minutes_to_starting_point=5,
            minutes_to_landing=20,
            route=route,
            contest=self.contest,
            start_time=self.navigation_task.start_time,
            finish_time=self.navigation_task.finish_time,
            allow_self_management=False,
        )
        self.client.force_login(user=self.user_owner)
        start_time = datetime.datetime.now(datetime.timezone.utc)
        data = {
            "starting_point_time": start_time.isoformat(),
            "contest_team": self.contest_team.pk,
            "adaptive_start": False,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        result = self.client.put(url, data=data, format="json")
        self.assertEqual(result.status_code, status.HTTP_201_CREATED)

        response = self.client.get("/api/v1/userprofile/my_future_flights/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()
        pprint(data)
        self.assertEqual(1, len(data))
        data = data[0]
        self.assertEqual(self.contest.pk, data["contest_id"])
        self.assertEqual(
            (start_time - datetime.timedelta(minutes=self.navigation_task.minutes_to_starting_point)),
            dateutil.parser.parse(data["takeoff_time"]),
        )

    def test_my_future_flights_reports_whether_it_can_be_cancelled(self, *args):
        self.contest.finish_time = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
        self.contest.save()
        self.client.force_login(user=self.user_owner)
        data = {
            "starting_point_time": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2)).isoformat(),
            "contest_team": self.contest_team.pk,
            "adaptive_start": False,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        self.assertEqual(self.client.put(url, data=data, format="json").status_code, status.HTTP_201_CREATED)

        # A future flight in a self-managed task, and the user may delete it (here as the contest manager).
        flights = self.client.get("/api/v1/userprofile/my_future_flights/").json()
        self.assertTrue(flights[0]["can_cancel"])

        self.navigation_task.allow_self_management = False
        self.navigation_task.save()
        flights = self.client.get("/api/v1/userprofile/my_future_flights/").json()
        self.assertFalse(flights[0]["can_cancel"])


class TestUserProfileDuplicatePersonEmail(APITransactionTestCase):
    """
    Separate from TestContestantGatesCalculation (and APITransactionTestCase rather than
    APITestCase/TestCase): constructing the fixture needs allow_duplicate_person_emails(), whose
    constraint-toggling DDL causes an implicit commit on MySQL. That would permanently commit
    TestCase's rollback-isolated fixtures instead of discarding them, leaking this test's
    duplicate-emailed Person into every later test in the suite. TransactionTestCase instead
    truncates tables after each test, which cleans up regardless.
    """

    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def test_profile_endpoint_tolerates_duplicate_person_emails(self, *args):
        user = get_user_model().objects.create(email="duplicate-person@example.com")
        self.client.force_login(user=user)
        # Person.email has no DB-level uniqueness constraint, so two rows can end up sharing an
        # email (see Sentry PYTHON-DJANGO-1Q: a race in get_or_create left one account with two
        # Person rows, 500ing on every request). The request must happen inside this block: the
        # get_queryset() fallback under test doesn't delete the duplicate, it just picks one, so
        # both rows are still there when the block exits and prunes them back to one - by then
        # it's too late to tell whether the fallback actually ran or there was never a duplicate.
        with allow_duplicate_person_emails():
            Person.objects.bulk_create(
                [
                    Person(first_name="Duplicate", last_name="One", email=user.email),
                    Person(first_name="Duplicate", last_name="Two", email=user.email),
                ]
            )
            response = self.client.get("/api/v1/userprofile/retrieve_profile/")
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
