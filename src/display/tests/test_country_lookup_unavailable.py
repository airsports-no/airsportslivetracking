"""
A slow or unavailable reverse-geocoding service (Nominatim) must not turn contest creation into a server error:
the organiser gets a form or validation error that says to try again, and keeps what they typed.
"""

from types import SimpleNamespace
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from geopy.exc import GeocoderRateLimited, GeocoderTimedOut, GeocoderUnavailable
from rest_framework import status
from rest_framework.test import APIClient

from display.models import Contest
from display.utilities import country_code_utilities
from display.utilities.country_code_utilities import (
    COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE,
    NOMINATIM_TIMEOUT_SECONDS,
    CountryLookupUnavailable,
    CountryNotFoundException,
    get_country_code_from_location,
)

LIVE_LOOKUP = SimpleNamespace(IS_UNIT_TESTING=False)


def patched_geolocator(*reverse_results):
    """Patch Nominatim so that successive reverse() calls return or raise the given results."""
    geolocator = mock.Mock()
    geolocator.reverse.side_effect = list(reverse_results)
    nominatim = mock.patch.object(country_code_utilities, "Nominatim", return_value=geolocator)
    live = mock.patch.object(country_code_utilities, "settings", LIVE_LOOKUP)
    return nominatim, live, geolocator


class LiveLookupMixin:
    def live_lookup(self, *reverse_results):
        nominatim, live, geolocator = patched_geolocator(*reverse_results)
        self.nominatim = nominatim.start()
        live.start()
        self.addCleanup(nominatim.stop)
        self.addCleanup(live.stop)
        return geolocator


def found(country_code):
    return SimpleNamespace(raw={"address": {"country_code": country_code}})


class TestGetCountryCodeFromLocation(LiveLookupMixin, SimpleTestCase):
    def test_returns_the_country_code(self):
        geolocator = self.live_lookup(found("se"))

        self.assertEqual("se", get_country_code_from_location(59.3, 18.0))
        self.nominatim.assert_called_once_with(user_agent="airsports.no", timeout=NOMINATIM_TIMEOUT_SECONDS)
        geolocator.reverse.assert_called_once_with("59.3, 18.0")

    def test_unavailable_twice_raises_country_lookup_unavailable(self):
        geolocator = self.live_lookup(GeocoderUnavailable("read timed out"), GeocoderUnavailable("read timed out"))

        with self.assertRaises(CountryLookupUnavailable):
            get_country_code_from_location(60.0, 11.0)
        self.assertEqual(2, geolocator.reverse.call_count)

    def test_timed_out_twice_raises_country_lookup_unavailable(self):
        self.live_lookup(GeocoderTimedOut("timed out"), GeocoderTimedOut("timed out"))

        with self.assertRaises(CountryLookupUnavailable):
            get_country_code_from_location(60.0, 11.0)

    def test_a_raw_connection_error_raises_country_lookup_unavailable(self):
        self.live_lookup(requests.ConnectionError("reset"), requests.ConnectionError("reset"))

        with self.assertRaises(CountryLookupUnavailable):
            get_country_code_from_location(60.0, 11.0)

    def test_one_timeout_is_retried(self):
        geolocator = self.live_lookup(GeocoderTimedOut("timed out"), found("dk"))

        self.assertEqual("dk", get_country_code_from_location(55.7, 12.6))
        self.assertEqual(2, geolocator.reverse.call_count)

    def test_rate_limit_is_not_retried(self):
        geolocator = self.live_lookup(GeocoderRateLimited("slow down"))

        with self.assertRaises(CountryLookupUnavailable):
            get_country_code_from_location(60.0, 11.0)
        self.assertEqual(1, geolocator.reverse.call_count)

    def test_no_country_still_raises_country_not_found(self):
        self.live_lookup(None)  # Nominatim returns None for a location in the open sea

        with self.assertRaises(CountryNotFoundException):
            get_country_code_from_location(0.0, -30.0)

    def test_other_errors_are_raised_unchanged(self):
        self.live_lookup(RuntimeError("bug"))

        with self.assertRaisesMessage(RuntimeError, "bug"):
            get_country_code_from_location(60.0, 11.0)


def contest_post(name):
    return {
        "name": name,
        "time_zone": "Europe/Oslo",
        "start_time": "2026-10-01T09:00",
        "finish_time": "2026-10-01T17:00",
        "location": "60.1,11.1",
        "summary_score_sorting_direction": "asc",
        "autosum_scores": True,
    }


class TestContestCreateFormWhenLookupIsUnavailable(LiveLookupMixin, TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create(email="lookup-unavailable@example.com")
        self.user.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.client.force_login(self.user)

    def assert_form_error_keeps_input(self, *reverse_results):
        self.live_lookup(*reverse_results)

        response = self.client.post(reverse("contest_create"), data=contest_post("Unlucky contest"))

        self.assertEqual(200, response.status_code)
        form = response.context["form"]
        self.assertEqual([COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE], form.non_field_errors())
        self.assertEqual("Unlucky contest", form["name"].value())
        self.assertEqual("60.1,11.1", form["location"].value())
        self.assertIn("Please try again in a moment.", response.content.decode())
        self.assertFalse(Contest.objects.filter(name="Unlucky contest").exists())

    def test_geocoder_unavailable_shows_a_form_error(self):
        self.assert_form_error_keeps_input(GeocoderUnavailable("read timed out"), GeocoderUnavailable("again"))

    def test_geocoder_timed_out_shows_a_form_error(self):
        self.assert_form_error_keeps_input(GeocoderTimedOut("timed out"), GeocoderTimedOut("again"))

    def test_creates_the_contest_when_the_retry_answers(self):
        self.live_lookup(GeocoderTimedOut("timed out"), found("no"))

        response = self.client.post(reverse("contest_create"), data=contest_post("Lucky contest"))

        self.assertEqual(302, response.status_code)
        self.assertEqual("NO", Contest.objects.get(name="Lucky contest").country)


class TestContestApiWhenLookupIsUnavailable(LiveLookupMixin, TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="lookup-unavailable-api@example.com", password="x")
        contest_creator, _ = Group.objects.get_or_create(name="ContestCreator")
        self.user.groups.add(contest_creator)
        self.user.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_contest_creation_is_a_validation_error(self):
        self.live_lookup(GeocoderUnavailable("read timed out"), GeocoderTimedOut("timed out"))

        response = self.client.post(
            "/api/v1/contests/",
            {
                "name": "API contest without country",
                "time_zone": "Europe/Oslo",
                "location": "60.0,11.0",
                "start_time": "2026-10-01T09:00:00Z",
                "finish_time": "2026-10-01T17:00:00Z",
            },
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn(COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE, response.json()["non_field_errors"])
        self.assertFalse(Contest.objects.filter(name="API contest without country").exists())

    def test_country_code_endpoint_answers_503(self):
        self.live_lookup(GeocoderTimedOut("timed out"), GeocoderTimedOut("timed out"))

        response = self.client.post(reverse("getcountrycode"), {"latitude": 60.0, "longitude": 11.0}, format="json")

        self.assertEqual(status.HTTP_503_SERVICE_UNAVAILABLE, response.status_code)
        self.assertEqual({"detail": COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE}, response.json())
