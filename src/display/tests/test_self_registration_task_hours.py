"""
A pilot booking their own flight must pick a starting point time inside the task's start and finish time (the hours the
Open for Registration list announces); organisers adding contestants are not held to it.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    ContestTeam,
    Contestant,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Team,
)
from display.services.self_registration import create_self_managed_contestant
from utilities.mock_utilities import TraccarMock

# 09:00-15:00 in Oslo (CEST, +02:00) on a day long gone by
TASK_START = datetime.datetime(2021, 6, 1, 7, 0, tzinfo=datetime.timezone.utc)
TASK_FINISH = datetime.datetime(2021, 6, 1, 13, 0, tzinfo=datetime.timezone.utc)


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestSelfRegistrationTaskHours(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        scorecard = get_default_scorecard()
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Test", file.readlines()[1:])
            route = editable_route.create_precision_route(True, scorecard)
        self.contest = Contest.objects.create(
            name="contest",
            time_zone="Europe/Oslo",
            start_time=TASK_START,
            finish_time=TASK_FINISH,
            location="60, 11",
        )
        self.navigation_task = NavigationTask.create(
            name="Hours task",
            original_scorecard=scorecard,
            minutes_to_starting_point=5,
            minutes_to_landing=20,
            route=route,
            contest=self.contest,
            start_time=TASK_START,
            finish_time=TASK_FINISH,
            allow_self_management=True,
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="Mister", last_name="Pilot", email="hours@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-HRS"))
        self.contest_team = ContestTeam.objects.create(team=team, contest=self.contest, air_speed=70)
        self.user = get_user_model().objects.create(email="hours@example.com")
        assign_perm("view_contest", self.user, self.contest)
        self.contest.is_public = True
        self.contest.save()
        self.navigation_task.is_public = True
        self.navigation_task.save()
        self.client.force_login(self.user)

    def book(self, starting_point_time, adaptive_start=False):
        url = reverse(
            "navigationtasks-contestant-self-registration",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        data = {
            "starting_point_time": starting_point_time,
            "contest_team": self.contest_team.pk,
            "adaptive_start": adaptive_start,
            "wind_speed": 5,
            "wind_direction": 170,
            "flight_mode": "real",
        }
        return self.client.put(url, data=data, format="json")

    def test_a_starting_point_time_inside_the_hours_is_accepted(self, *args):
        for time in ("2021-06-01T11:00:00+02:00", "2021-06-01T09:00:00+02:00", "2021-06-01T15:00:00+02:00"):
            result = self.book(time)
            self.assertEqual(result.status_code, status.HTTP_201_CREATED, (time, result.content))

    def test_a_starting_point_time_before_the_hours_is_refused_with_the_hours(self, *args):
        result = self.book("2021-06-01T08:59:00+02:00")
        self.assertEqual(result.status_code, status.HTTP_400_BAD_REQUEST, result.content)
        message = result.json()[0]
        self.assertIn("2021-06-01 08:59", message)
        self.assertIn("on 2021-06-01 between 09:00 and 15:00", message)
        self.assertIn("Europe/Oslo", message)
        self.assertEqual(0, Contestant.objects.count())

    def test_a_starting_point_time_after_the_hours_is_refused(self, *args):
        # Sent in UTC: the message is still in the contest's time zone
        result = self.book("2021-06-01T13:01:00Z")
        self.assertEqual(result.status_code, status.HTTP_400_BAD_REQUEST, result.content)
        self.assertIn("between 09:00 and 15:00", result.json()[0])
        self.assertEqual(0, Contestant.objects.count())

    def test_adaptive_start_is_judged_by_the_chosen_time_not_by_its_hour_either_side(self, *args):
        # The hour before the chosen time (tracking from 08:30) lies before the task's start, the chosen time does not
        result = self.book("2021-06-01T09:30:00+02:00", adaptive_start=True)
        self.assertEqual(result.status_code, status.HTTP_201_CREATED, result.content)
        result = self.book("2021-06-01T15:30:00+02:00", adaptive_start=True)
        self.assertEqual(result.status_code, status.HTTP_400_BAD_REQUEST, result.content)

    def test_organisers_adding_a_contestant_are_not_held_to_the_hours(self, *args):
        contestant = create_self_managed_contestant(
            self.navigation_task,
            self.contest_team,
            datetime.datetime(2021, 6, 1, 20, 0, tzinfo=datetime.timezone.utc),
            adaptive_start=False,
            wind_speed=0,
            wind_direction=0,
        )
        self.assertEqual(1, Contestant.objects.filter(pk=contestant.pk).count())
