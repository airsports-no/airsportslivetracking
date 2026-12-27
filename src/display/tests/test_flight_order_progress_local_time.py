"""
The Flight Order Management page (navigationtask_flightordersprogress) must show each contestant's
take-off time in the contest's time zone, like the task page does. It used to pass
``takeoff_time_local`` through Django's ``date`` filter, which converts aware datetimes back to the
active (UTC) time zone, so a 09:55 Oslo take-off was shown as 08:55.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, Contestant, Crew, NavigationTask, Person, Route, Team
from utilities.mock_utilities import TraccarMock


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestFlightOrderProgressLocalTime(TestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        # A winter date, so Europe/Oslo is UTC+1: 08:55 UTC is 09:55 local.
        takeoff = datetime.datetime(2030, 1, 15, 8, 55, tzinfo=datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Local Time Contest",
            is_public=False,
            start_time=takeoff - datetime.timedelta(days=1),
            finish_time=takeoff + datetime.timedelta(days=1),
            time_zone="Europe/Oslo",
            location="60, 11",
        )
        self.navigation_task = NavigationTask.create(
            name="Local Time Task",
            original_scorecard=get_default_scorecard(),
            route=Route.objects.create(name="Route"),
            contest=self.contest,
            start_time=takeoff - datetime.timedelta(hours=2),
            finish_time=takeoff + datetime.timedelta(hours=4),
        )
        crew = Crew.objects.create(member1=Person.objects.create(first_name="A", last_name="B", email="p@example.com"))
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-LTZ"))
        Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=takeoff,
            finished_by_time=takeoff + datetime.timedelta(hours=2),
            tracker_start_time=takeoff - datetime.timedelta(minutes=30),
            tracker_device_id="local_time_device",
            contestant_number=1,
        )
        self.manager = get_user_model().objects.create(email="manager@example.com")
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)

    def test_takeoff_time_is_shown_in_contest_time_zone(self, *args):
        self.client.force_login(user=self.manager)
        response = self.client.get(
            reverse("navigationtask_flightordersprogress", kwargs={"pk": self.navigation_task.pk})
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("2030-01-15 09:55:00", content)
        self.assertNotIn("2030-01-15 08:55:00", content)
