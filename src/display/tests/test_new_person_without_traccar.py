"""
Adding a new person (the team form's pilot "New") must not depend on Traccar being up. The person and team are created,
the person is marked ``traccar_devices_registered = False`` and the devices are registered later by
display.services.person_devices.ensure_person_devices: the periodic task, giving the person a flight, and the app asking
for its profile or current flight. A Traccar outage must not fail saving a hardware-tracker contestant either.
"""

import datetime
from contextlib import ExitStack
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, ContestTeam, Contestant, Crew, NavigationTask, Person, Route, Team
from display.services import person_devices
from display.tasks import register_pending_person_devices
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
TARGETS = (
    "display.signals.get_traccar_instance",
    "display.models.contestant.get_traccar_instance",
    "display.services.person_devices.get_traccar_instance",
)


def traccar_that(**attributes):
    traccar = build_traccar_mock()
    traccar.get_or_create_device.return_value = ({"id": 1, "name": ""}, True)
    for name, value in attributes.items():
        getattr(traccar, name).side_effect = value if isinstance(value, Exception) else None
        if not isinstance(value, Exception):
            getattr(traccar, name).return_value = value
    return traccar


def using(traccar):
    stack = ExitStack()
    for target in TARGETS:
        stack.enter_context(patch(target, return_value=traccar))
    return stack


def down():
    return traccar_that(get_or_create_device=requests.ConnectionError("traccar is down"))


def refuses_the_login():
    # What the facade does for a 401 it cannot get past: no device comes back
    return traccar_that(get_or_create_device=(None, True))


def times_out():
    return traccar_that(get_or_create_device=requests.Timeout("timed out"))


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
        with using(traccar):
            return self.client.post(self.url, PAYLOAD, format="json")

    def _new_person(self, traccar, email="someone@example.com"):
        with using(traccar):
            return Person.objects.create(first_name="Some", last_name="One", email=email, validated=True)

    def _assert_created_but_pending(self, traccar):
        response = self._register_with(traccar)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("tracking service is not reachable", response.json()["tracking_notice"])
        person = Person.objects.get(email="wil@example.com")
        self.assertFalse(person.traccar_devices_registered)
        self.assertTrue(ContestTeam.objects.filter(contest=self.contest, team__crew__member1=person).exists())
        return person

    def test_traccar_unreachable(self):
        self._assert_created_but_pending(down())

    def test_traccar_rejects_the_login(self):
        self._assert_created_but_pending(refuses_the_login())

    def test_traccar_times_out(self):
        self._assert_created_but_pending(times_out())

    def test_the_session_login_itself_failing_is_survived(self):
        with patch("display.signals.get_traccar_instance", side_effect=requests.HTTPError("401 Unauthorized")):
            response = self.client.post(self.url, PAYLOAD, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Person.objects.get(email="wil@example.com").traccar_devices_registered)

    def test_a_healthy_creation_is_unchanged(self):
        traccar = traccar_that()
        response = self._register_with(traccar)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("tracking_notice", response.json())
        person = Person.objects.get(email="wil@example.com")
        self.assertTrue(person.traccar_devices_registered)
        registered = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertEqual(registered, [person.app_tracking_id, person.simulator_tracking_id])
        traccar.update_device_name.assert_not_called()

    def test_ensure_registers_the_devices_and_clears_the_mark(self):
        person = self._person_pending()
        traccar = traccar_that()
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(person))
        person.refresh_from_db()
        self.assertTrue(person.traccar_devices_registered)
        registered = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertEqual(registered, [person.app_tracking_id, person.simulator_tracking_id])

    def test_ensure_leaves_the_mark_and_does_not_raise_while_traccar_is_down(self):
        person = self._person_pending()
        with using(down()):
            self.assertFalse(person_devices.ensure_person_devices(person))
        person.refresh_from_db()
        self.assertFalse(person.traccar_devices_registered)

    def _person_pending(self, email="pending@example.com"):
        person = self._new_person(down(), email=email)
        self.assertFalse(person.traccar_devices_registered)
        return person

    # The periodic task
    def test_the_periodic_task_registers_marked_people(self):
        first = self._person_pending("first@example.com")
        second = self._person_pending("second@example.com")
        healthy = self._new_person(traccar_that(), email="healthy@example.com")
        traccar = traccar_that()
        with using(traccar):
            register_pending_person_devices()
        for person in (first, second, healthy):
            person.refresh_from_db()
            self.assertTrue(person.traccar_devices_registered)
        # two people times two devices: the healthy person was not touched
        self.assertEqual(traccar.get_or_create_device.call_count, 4)

    def test_the_periodic_task_is_a_no_op_with_nothing_pending(self):
        self._new_person(traccar_that(), email="fine@example.com")
        traccar = traccar_that()
        with using(traccar):
            register_pending_person_devices()
        traccar.get_or_create_device.assert_not_called()

    def test_the_periodic_task_survives_traccar_still_being_down_and_gives_up_early(self):
        people = [self._person_pending(f"p{i}@example.com") for i in range(6)]
        traccar = down()
        with using(traccar):
            register_pending_person_devices()
        for person in people:
            person.refresh_from_db()
            self.assertFalse(person.traccar_devices_registered)
        # it stopped after three failures in a row instead of timing out on every person
        self.assertEqual(traccar.get_or_create_device.call_count, person_devices.CONSECUTIVE_FAILURES_BEFORE_GIVING_UP)

    def test_the_periodic_task_is_bounded_per_run(self):
        for i in range(3):
            self._person_pending(f"bounded{i}@example.com")
        with using(traccar_that()):
            registered, failed = person_devices.register_pending_people(limit=2)
        self.assertEqual((registered, failed), (2, 0))
        self.assertEqual(Person.objects.filter(traccar_devices_registered=False).count(), 1)

    # The app asks
    def test_the_app_profile_request_registers_the_devices(self):
        person = self._person_pending("app@example.com")
        user = get_user_model().objects.create_user(email="app@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(user)
        traccar = traccar_that()
        with using(traccar):
            response = client.get("/api/v1/userprofile/retrieve_profile/")
        self.assertEqual(response.status_code, 200, response.content)
        person.refresh_from_db()
        self.assertTrue(person.traccar_devices_registered)

    def test_the_app_profile_request_does_not_fail_while_traccar_is_down(self):
        person = self._person_pending("app2@example.com")
        user = get_user_model().objects.create_user(email="app2@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(user)
        with using(down()):
            response = client.get("/api/v1/userprofile/retrieve_profile/")
        self.assertEqual(response.status_code, 200, response.content)
        person.refresh_from_db()
        self.assertFalse(person.traccar_devices_registered)

    # A rename
    def test_a_rename_during_an_outage_does_not_fail_and_is_corrected_later(self):
        person = self._new_person(traccar_that(), email="rename@example.com")
        outage = down()
        outage.update_device_name.side_effect = requests.ConnectionError("traccar is down")
        with using(outage):
            person.first_name = "Renamed"
            person.save()
        person.refresh_from_db()
        self.assertFalse(person.traccar_devices_registered)
        traccar = traccar_that()
        traccar.get_or_create_device.return_value = ({"id": 1, "name": "Some One"}, False)
        traccar.update_device_name.return_value = True
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(person))
        traccar.update_device_name.assert_any_call(str(person), person.app_tracking_id)
        person.refresh_from_db()
        self.assertTrue(person.traccar_devices_registered)


class TestFlightsAndTrackers(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        now = datetime.datetime.now(datetime.timezone.utc)
        self.now = now
        contest = Contest.objects.create(
            name="Flights", start_time=now, finish_time=now + datetime.timedelta(days=1), location="60, 11"
        )
        self.task = NavigationTask.create(
            name="Flights task",
            original_scorecard=get_default_scorecard(),
            route=Route.objects.create(name="Flights route"),
            contest=contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )

    def _team(self, traccar, email="flier@example.com"):
        with using(traccar):
            person = Person.objects.create(first_name="Fl", last_name="Ier", email=email, validated=True)
        crew = Crew.objects.create(member1=person)
        return person, Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-FLY"))

    def _contestant(self, team, **overrides):
        values = dict(
            team=team,
            navigation_task=self.task,
            takeoff_time=self.now + datetime.timedelta(hours=1),
            finished_by_time=self.now + datetime.timedelta(hours=2),
            tracker_start_time=self.now + datetime.timedelta(minutes=30),
            tracker_device_id="",
            contestant_number=1,
        )
        values.update(overrides)
        return Contestant.objects.create(**values)

    def test_giving_a_flight_to_a_marked_person_registers_the_devices(self):
        person, team = self._team(down())
        self.assertFalse(person.traccar_devices_registered)
        traccar = traccar_that()
        with using(traccar):
            self._contestant(team)
        person.refresh_from_db()
        self.assertTrue(person.traccar_devices_registered)
        registered = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertEqual(registered, [person.app_tracking_id, person.simulator_tracking_id])

    def test_giving_a_flight_does_not_fail_while_traccar_is_down(self):
        person, team = self._team(down())
        with using(down()):
            contestant = self._contestant(team)
        self.assertIsNotNone(contestant.pk)
        person.refresh_from_db()
        self.assertFalse(person.traccar_devices_registered)

    def test_a_hardware_tracker_contestant_is_saved_during_an_outage_and_the_device_registered_later(self):
        person, team = self._team(traccar_that())
        with using(down()):
            contestant = self._contestant(team, tracker_device_id="HW-123", tracking_device="device")
        self.assertIsNotNone(contestant.pk)
        traccar = traccar_that()
        with using(traccar):
            register_pending_person_devices()
        registered = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertIn("HW-123", registered)
        self.assertTrue(person.traccar_devices_registered)
