"""
Coverage for ContestViewSet.remove_person_picture_background - restores the classic
clear_profile_image_background view's capability (deleted as seemingly-orphaned during the
RegisterTeamWizard->SPA migration) as a REST action, now surfaced from the admin team
registration form when an existing pilot/copilot is selected. The work is queued for the Celery
worker (it answers 202 with a status url, like the generation of the flight order PDFs) and the
status endpoint tells the page how it went.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from display.models import Contest, Person
from display.tasks import person_picture_background_cache_key

_TINY_GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")


def _make_contest(owner):
    contest = Contest.objects.create(
        name="Remove background contest",
        time_zone="Europe/Oslo",
        start_time=datetime.datetime(2026, 10, 1, 9, 0, tzinfo=datetime.timezone.utc),
        finish_time=datetime.datetime(2026, 10, 1, 17, 0, tzinfo=datetime.timezone.utc),
        location="60.0,11.0",
    )
    contest.initialise(owner)
    return contest


class TestRemovePersonPictureBackgroundApi(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="bg-owner@example.com", password="secret")
        self.contest = _make_contest(self.owner)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.person = Person.objects.create(
            first_name="Has",
            last_name="Picture",
            email="bg-pilot@example.com",
            picture=SimpleUploadedFile("original.gif", _TINY_GIF, content_type="image/gif"),
        )
        self.url = f"/api/v1/contests/{self.contest.pk}/remove-person-picture-background/{self.person.pk}/"

    @patch("display.viewsets.remove_person_picture_background_task")
    def test_queues_the_task_and_answers_at_once_with_a_status_url(self, mock_task):
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED, response.content)
        body = response.json()
        mock_task.delay.assert_called_once_with(self.person.pk, body["job_id"])
        self.assertEqual(
            body["status_check_url"], f"{self.url}status/?job={body['job_id']}", "the page polls this address"
        )
        self.person.refresh_from_db()
        self.assertNotIn("nobg_", self.person.picture.name, "nothing is changed before the worker is done")

    @patch("display.viewsets.remove_person_picture_background_task")
    def test_person_with_no_picture_returns_400_and_queues_nothing(self, mock_task):
        person_without_picture = Person.objects.create(
            first_name="No", last_name="Picture", email="no-picture@example.com"
        )
        url = f"/api/v1/contests/{self.contest.pk}/remove-person-picture-background/{person_without_picture.pk}/"

        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        mock_task.delay.assert_not_called()

    @patch("display.viewsets.remove_person_picture_background_task")
    def test_non_editor_gets_404_not_403_and_queues_nothing(self, mock_task):
        other_user = get_user_model().objects.create_user(email="bg-other@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(other_user)

        response = client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        mock_task.delay.assert_not_called()

    def test_anonymous_user_is_refused(self):
        response = APIClient().post(self.url)

        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    @patch("display.viewsets.remove_person_picture_background_task")
    def test_unknown_person_returns_404(self, mock_task):
        url = f"/api/v1/contests/{self.contest.pk}/remove-person-picture-background/999999/"

        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        mock_task.delay.assert_not_called()


class TestRemovePersonPictureBackgroundStatusApi(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="bg-status-owner@example.com", password="secret")
        self.contest = _make_contest(self.owner)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.person = Person.objects.create(first_name="Has", last_name="Picture", email="bg-status@example.com")
        self.job = "abc123"
        self.url = f"/api/v1/contests/{self.contest.pk}/remove-person-picture-background/{self.person.pk}/status/"
        caches["durable"].delete(person_picture_background_cache_key(self.person.pk, self.job))

    def tearDown(self):
        caches["durable"].delete(person_picture_background_cache_key(self.person.pk, self.job))

    def test_pending_until_the_worker_has_stored_a_result(self):
        response = self.client.get(self.url, {"job": self.job})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {"status": "pending"})

    def test_complete_gives_the_absolute_url_of_the_new_picture(self):
        caches["durable"].set(
            person_picture_background_cache_key(self.person.pk, self.job),
            {"status": "complete", "picture": "/media/nobg_a.png"},
        )

        response = self.client.get(self.url, {"job": self.job})

        self.assertEqual(response.json(), {"status": "complete", "picture": "http://testserver/media/nobg_a.png"})

    def test_error_message_is_readable(self):
        caches["durable"].set(
            person_picture_background_cache_key(self.person.pk, self.job),
            {"status": "error", "message": "The file is not a picture that can be read."},
        )

        response = self.client.get(self.url, {"job": self.job})

        self.assertEqual(
            response.json(),
            {
                "status": "error",
                "message": "The background could not be removed: The file is not a picture that can be read.",
            },
        )

    def test_a_result_of_another_person_is_not_shown(self):
        caches["durable"].set(
            person_picture_background_cache_key(self.person.pk + 1, self.job),
            {"status": "complete", "picture": "/media/other.png"},
        )

        response = self.client.get(self.url, {"job": self.job})

        self.assertEqual(response.json(), {"status": "pending"})
        caches["durable"].delete(person_picture_background_cache_key(self.person.pk + 1, self.job))

    def test_job_is_required(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_non_editor_gets_404(self):
        other_user = get_user_model().objects.create_user(email="bg-status-other@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(other_user)

        response = client.get(self.url, {"job": self.job})

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
