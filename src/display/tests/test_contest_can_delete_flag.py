"""The contest payload says whether the requester may delete (the "manage & delete" level), which is what removing a
registered team needs; a helper with only "manage" must not be offered the remove button."""

import datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from display.models import Contest


class TestContestCanDeleteFlag(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(email="can-delete-owner@example.com", password="secret")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.helper = user_model.objects.create_user(email="can-delete-helper@example.com", password="secret")
        self.contest = Contest.objects.create(
            name="Can delete contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime(2026, 10, 1, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 10, 1, 17, 0, tzinfo=datetime.timezone.utc),
            location="60.0,11.0",
        )
        self.contest.initialise(self.owner)
        assign_perm("view_contest", self.helper, self.contest)
        assign_perm("change_contest", self.helper, self.contest)

    def _payload_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        response = client.get(f"/api/v1/contests/{self.contest.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_the_owner_may_delete(self):
        body = self._payload_for(self.owner)
        self.assertTrue(body["is_editor"])
        self.assertTrue(body["can_delete"])

    def test_a_helper_with_manage_only_may_not(self):
        body = self._payload_for(self.helper)
        self.assertTrue(body["is_editor"])
        self.assertFalse(body["can_delete"])
