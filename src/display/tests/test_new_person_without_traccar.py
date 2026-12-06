"""
Adding a new person (the team form's pilot "New") must not depend on Traccar being up: the person and team are created,
the failure is only logged, and the devices are registered later, when the app asks for its profile or current flight
(display.signals.ensure_person_traccar_devices).
"""

import datetime
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from display.models import Contest, ContestTeam, Person
from display.signals import ensure_person_traccar_devices
from utilities.mock_utilities import build_traccar_mock

PAYLOAD = {
    "pilot": {"mode": "create", "first_name": "Wilhelmina", "last_name": "Windshear", "email": "wil@example.com"},
    "copilot": {"mode": "skip"},
    "aeroplane": {"registration": "LN-ZQ9", "type": "", "colour": ""},
    "club": {"name": "Lakeside Loop Flyers", "country": "NO"},
    "air_speed": 70,
    "tracking_service": "traccar",
    "tracking_device": "pilot_app",
}


class TestNewPersonWithoutTraccar(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.owner = get_user_model().objects.create_user(email="owner-no-traccar@example.com", password="secret")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.contest = Contest.objects.create(
            name="No Traccar contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime(2026, 10, 1, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 10, 1, 17, 0, tzinfo=datetime.timezone.utc),
            location="60.0,11.0",
        )
        self.contest.initialise(self.owner)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = f"/api/v1/contests/{self.contest.pk}/register_team/"

    def _register_with(self, traccar):
        with patch("display.signals.get_traccar_instance", return_value=traccar):
            return self.client.post(self.url, PAYLOAD, format="json")

    def _assert_created_and_later_registered(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        person = Person.objects.get(email="wil@example.com")
        self.assertTrue(ContestTeam.objects.filter(contest=self.contest, team__crew__member1=person).exists())
        later = build_traccar_mock()
        later.get_or_create_device.return_value = ({"id": 1}, True)
        with patch("display.signals.get_traccar_instance", return_value=later):
            self.assertTrue(ensure_person_traccar_devices(person))
        registered = [call.args[1] for call in later.get_or_create_device.call_args_list]
        self.assertEqual(registered, [person.app_tracking_id, person.simulator_tracking_id])

    def test_traccar_unreachable(self):
        traccar = build_traccar_mock()
        traccar.get_or_create_device.side_effect = requests.ConnectionError("traccar is down")
        self._assert_created_and_later_registered(self._register_with(traccar))

    def test_traccar_rejects_the_login(self):
        traccar = build_traccar_mock()
        traccar.get_or_create_device.side_effect = requests.HTTPError("401 Client Error: Unauthorized")
        self._assert_created_and_later_registered(self._register_with(traccar))

    def test_a_failed_ensure_does_not_raise_and_backs_off(self):
        with patch("display.signals.get_traccar_instance", return_value=build_traccar_mock()):
            person = Person.objects.create(first_name="A", last_name="B", email="ab@example.com", validated=True)
        cache.clear()
        traccar = build_traccar_mock()
        traccar.get_or_create_device.side_effect = requests.ConnectionError("down")
        with patch("display.signals.get_traccar_instance", return_value=traccar):
            self.assertFalse(ensure_person_traccar_devices(person))
            calls = traccar.get_or_create_device.call_count
            self.assertFalse(ensure_person_traccar_devices(person))
        self.assertEqual(traccar.get_or_create_device.call_count, calls)

    def test_the_app_profile_request_registers_the_devices(self):
        with patch("display.signals.get_traccar_instance", return_value=build_traccar_mock()):
            person = Person.objects.create(first_name="A", last_name="B", email="ab2@example.com", validated=True)
        cache.clear()
        user = get_user_model().objects.create_user(email="ab2@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(user)
        traccar = build_traccar_mock()
        traccar.get_or_create_device.return_value = ({"id": 1}, True)
        with patch("display.signals.get_traccar_instance", return_value=traccar):
            response = client.get("/api/v1/userprofile/retrieve_profile/")
        self.assertEqual(response.status_code, 200, response.content)
        registered = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertEqual(registered, [person.app_tracking_id, person.simulator_tracking_id])
