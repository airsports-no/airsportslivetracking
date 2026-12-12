"""
Crew contact details (e-mail, phone and the person's internal bookkeeping) are limited to the contest's managers and to
the person themselves. Names, picture and country stay public: the live map shows them.
"""

import datetime
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from display.default_scorecards.create_scorecards import create_scorecards
from display.models import (
    Aeroplane,
    Contest,
    ContestTeam,
    Contestant,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Scorecard,
    Team,
)
from display.serialisers import ContestantNestedTeamSerialiser
from utilities.mock_utilities import TraccarMock
from websocket_channels import WebsocketFacade, serialize_contestant

START = datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc)
PILOT_EMAIL = "pilot-contact@example.com"
NAVIGATOR_EMAIL = "navigator-contact@example.com"
PILOT_PHONE = "+4741234567"
NAVIGATOR_PHONE = "+4741234568"
PRIVATE_FIELDS = ("email", "phone", "validated", "creation_time", "app_aircraft_registration")


class CrewContactPrivacyTest(TestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *_args):
        create_scorecards()
        User = get_user_model()
        self.manager = User.objects.create(email="manager-contact@example.com")
        self.stranger = User.objects.create(email="stranger-contact@example.com")
        self.pilot_user = User.objects.create(email=PILOT_EMAIL)
        scorecard = Scorecard.get_originals().get(shortcut_name="FAI Precision")
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Crew contact route", file.readlines()[1:])
            route = editable_route.create_precision_route(True, scorecard)
        self.contest = Contest.objects.create(
            name="Crew contact contest",
            time_zone="Europe/Oslo",
            start_time=START,
            finish_time=START + datetime.timedelta(hours=8),
            location="60.0,11.0",
            is_public=True,
            created_by=self.manager,
        )
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)
        self.task = NavigationTask.create(
            name="Crew contact task",
            contest=self.contest,
            route=route,
            original_scorecard=scorecard,
            start_time=START.isoformat(),
            finish_time=(START + datetime.timedelta(hours=8)).isoformat(),
            is_public=True,
        )
        pilot = Person.objects.create(first_name="Pia", last_name="Pilot", email=PILOT_EMAIL, phone=PILOT_PHONE)
        navigator = Person.objects.create(
            first_name="Nils", last_name="Navigator", email=NAVIGATOR_EMAIL, phone=NAVIGATOR_PHONE
        )
        self.team = Team.objects.create(
            crew=Crew.objects.create(member1=pilot, member2=navigator),
            aeroplane=Aeroplane.objects.create(registration="LN-PRIV"),
        )
        ContestTeam.objects.create(contest=self.contest, team=self.team, air_speed=70)
        self.contestant = Contestant.objects.create(
            navigation_task=self.task,
            team=self.team,
            contestant_number=1,
            takeoff_time=START + datetime.timedelta(minutes=30),
            tracker_start_time=START + datetime.timedelta(minutes=10),
            finished_by_time=START + datetime.timedelta(hours=3),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        self.url = f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.task.pk}/"

    def fetch(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        response = client.get(self.url)
        self.assertEqual(200, response.status_code, response.content)
        return response, response.json()

    def members(self, payload):
        crew = payload["contestant_set"][0]["team"]["crew"]
        return crew["member1"], crew["member2"]

    def assertNoContact(self, member):
        for field in PRIVATE_FIELDS:
            self.assertNotIn(field, member)

    def test_anonymous_gets_names_but_no_contact_details(self):
        response, payload = self.fetch()
        pilot, navigator = self.members(payload)
        self.assertEqual("Pia", pilot["first_name"])
        self.assertEqual("Nils", navigator["first_name"])
        self.assertIn("id", pilot)
        self.assertNoContact(pilot)
        self.assertNoContact(navigator)
        text = response.content.decode()
        for secret in (PILOT_EMAIL, NAVIGATOR_EMAIL, PILOT_PHONE, NAVIGATOR_PHONE):
            self.assertNotIn(secret, text)

    def test_the_tracker_display_does_not_carry_the_crew_addresses(self):
        response, payload = self.fetch()
        self.assertNotIn(PILOT_EMAIL, response.content.decode())

    def test_logged_in_non_manager_gets_no_contact_details(self):
        response, payload = self.fetch(self.stranger)
        pilot, navigator = self.members(payload)
        self.assertNoContact(pilot)
        self.assertNoContact(navigator)
        self.assertNotIn(NAVIGATOR_EMAIL, response.content.decode())

    def test_manager_still_gets_contact_details(self):
        _, payload = self.fetch(self.manager)
        pilot, navigator = self.members(payload)
        self.assertEqual(PILOT_EMAIL, pilot["email"])
        self.assertIn("phone", pilot)
        self.assertEqual(NAVIGATOR_EMAIL, navigator["email"])

    def test_a_person_sees_only_their_own_contact_details(self):
        _, payload = self.fetch(self.pilot_user)
        pilot, navigator = self.members(payload)
        self.assertEqual(PILOT_EMAIL, pilot["email"])
        self.assertNoContact(navigator)

    def test_serialiser_without_request_gives_no_contact_details(self):
        data = ContestantNestedTeamSerialiser(self.contestant).data
        self.assertNoContact(data["team"]["crew"]["member1"])

    def test_team_endpoint_is_limited_the_same_way(self):
        client = APIClient()
        client.force_authenticate(self.stranger)
        response = client.get(f"/api/v1/contests/{self.contest.pk}/teams/")
        self.assertEqual(200, response.status_code, response.content)
        self.assertNotIn(PILOT_EMAIL, response.content.decode())
        client.force_authenticate(self.manager)
        response = client.get(f"/api/v1/contests/{self.contest.pk}/teams/")
        self.assertIn(PILOT_EMAIL, response.content.decode())

    def test_websocket_payloads_never_contain_contact_details(self):
        text = json.dumps(serialize_contestant(self.contestant), default=str)
        for secret in (PILOT_EMAIL, NAVIGATOR_EMAIL, PILOT_PHONE, NAVIGATOR_PHONE):
            self.assertNotIn(secret, text)
        sent = []
        facade = WebsocketFacade()
        with patch.object(WebsocketFacade, "_safe_group_send", lambda self, group, data: sent.append(data)):
            facade.transmit_teams(self.contest)
        text = json.dumps(sent, default=str)
        self.assertIn("Pia", text)
        for secret in (PILOT_EMAIL, NAVIGATOR_EMAIL, PILOT_PHONE, NAVIGATOR_PHONE):
            self.assertNotIn(secret, text)
