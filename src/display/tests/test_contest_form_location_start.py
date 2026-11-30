import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from display.forms import CONTEST_LOCATION_FALLBACK_VIEW, ContestForm
from display.models import Contest


def contest_post(name, location):
    return {
        "name": name,
        "time_zone": "Europe/Oslo",
        "start_time": "2026-10-01T09:00",
        "finish_time": "2026-10-01T17:00",
        "location": location,
        "summary_score_sorting_direction": "asc",
        "autosum_scores": True,
    }


class TestContestFormLocationStart(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create(email="location-start@example.com")
        self.user.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.client.force_login(self.user)

    def create_contest(self, name, location):
        response = self.client.post(reverse("contest_create"), data=contest_post(name, location))
        self.assertEqual(302, response.status_code)
        return Contest.objects.get(name=name)

    def test_new_contest_without_earlier_contest_starts_in_europe_with_empty_value(self):
        response = self.client.get(reverse("contest_create"))

        self.assertEqual(200, response.status_code)
        form = response.context["form"]
        self.assertFalse(form["location"].value())
        self.assertEqual(
            CONTEST_LOCATION_FALLBACK_VIEW, json.loads(form.fields["location"].widget.attrs["data-start-view"])
        )
        content = response.content.decode()
        self.assertIn("data-start-view", content)
        self.assertIn("Click the map where the contest takes place.", content)
        self.assertNotIn("Starts at your last contest", content)

    def test_new_contest_starts_at_and_prefills_the_last_contest_location(self):
        self.create_contest("First contest", "60.1,11.1")
        self.create_contest("Second contest", "58.5,8.7")

        response = self.client.get(reverse("contest_create"))

        form = response.context["form"]
        self.assertEqual("58.5,8.7", form["location"].value())
        self.assertNotIn("data-start-view", form.fields["location"].widget.attrs)
        content = response.content.decode()
        self.assertIn("58.5,8.7", content)
        self.assertIn("Click the map where the contest takes place.", content)
        self.assertIn("Starts at your last contest", content)
        self.assertIn("Click the map to change it.", content)

    def test_other_users_contests_are_not_used(self):
        other = get_user_model().objects.create(email="other-organiser@example.com")
        other.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.client.force_login(other)
        self.create_contest("Someone else's contest", "58.5,8.7")
        self.client.force_login(self.user)

        form = self.client.get(reverse("contest_create")).context["form"]

        self.assertFalse(form["location"].value())
        self.assertIn("data-start-view", form.fields["location"].widget.attrs)

    def test_form_for_an_existing_contest_is_unchanged(self):
        contest = self.create_contest("Existing contest", "60.1,11.1")
        self.create_contest("Later contest", "58.5,8.7")

        form = ContestForm(instance=contest, user=self.user)

        self.assertEqual("60.1,11.1", form["location"].value())
        self.assertNotIn("data-start-view", form.fields["location"].widget.attrs)
        self.assertNotIn("last contest", form.fields["location"].help_text)

    def test_submitting_without_location_still_fails(self):
        self.create_contest("Earlier contest", "58.5,8.7")

        response = self.client.post(reverse("contest_create"), data=contest_post("No location", ""))

        self.assertEqual(200, response.status_code)
        self.assertFalse(Contest.objects.filter(name="No location").exists())
        self.assertTrue(response.context["form"].errors)
        # The form shown again with the error still gets the Europe view for an empty location
        self.assertIn("data-start-view", response.context["form"].fields["location"].widget.attrs)
