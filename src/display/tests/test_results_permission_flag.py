"""
The contest results are cached by the CDN, which does not key on the session, so they must be the same for every
viewer; whether the viewer may change the contest comes from the uncached contests/<id>/my_permissions/.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITransactionTestCase

from display.models import Contest
from display.serialisers import ContestResultsDetailsSerialiser
from websocket_channels import WebsocketFacade


class ContestResultsPermissionFlagTests(APITransactionTestCase):
    def setUp(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Results Contest",
            start_time=now - datetime.timedelta(days=1),
            finish_time=now + datetime.timedelta(days=1),
            time_zone="UTC",
            is_public=True,
        )
        user_model = get_user_model()
        self.organiser = user_model.objects.create(email="organiser@example.com")
        assign_perm("display.view_contest", self.organiser, self.contest)
        assign_perm("display.change_contest", self.organiser, self.contest)
        self.plain_user = user_model.objects.create(email="viewer@example.com")

    def _get_as(self, user, url_name):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(reverse(url_name, kwargs={"pk": self.contest.pk}))

    def test_results_are_the_same_for_every_viewer_and_carry_no_permission_flag(self):
        responses = [self._get_as(user, "contests-results-details") for user in (None, self.plain_user, self.organiser)]
        for response in responses:
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
            self.assertNotIn("permission_change_contest", response.json())
            self.assertIn("public", response["Cache-Control"])
        self.assertEqual(responses[0].content, responses[1].content)
        self.assertEqual(responses[0].content, responses[2].content)

    def test_my_permissions_answers_per_user_and_is_never_shared_cached(self):
        expected = {None: False, self.plain_user: False, self.organiser: True}
        for user, can_change in expected.items():
            response = self._get_as(user, "contests-my-permissions")
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
            self.assertEqual(response.json(), {"change_contest": can_change})
            cache_control = response["Cache-Control"]
            self.assertIn("private", cache_control)
            self.assertIn("no-store", cache_control)
            self.assertNotIn("public", cache_control)

    def test_my_permissions_of_a_private_contest_is_not_given_to_outsiders(self):
        self.contest.is_public = False
        self.contest.save()
        for user in (None, self.plain_user):
            response = self._get_as(user, "contests-my-permissions")
            self.assertIn(response.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))
        response = self._get_as(self.organiser, "contests-my-permissions")
        self.assertEqual(response.json(), {"change_contest": True})

    def test_websocket_results_message_carries_no_permission_flag(self):
        with patch.object(WebsocketFacade, "_safe_group_send") as group_send:
            WebsocketFacade().transmit_contest_results(self.contest)
        message = group_send.call_args.args[1]
        self.assertNotIn("permission_change_contest", message["content"]["results"])
        self.assertEqual(message["content"]["results"], ContestResultsDetailsSerialiser(self.contest).data)
