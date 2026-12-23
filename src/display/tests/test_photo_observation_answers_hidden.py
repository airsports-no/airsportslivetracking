"""
The judging of the crews' photo observations follows the task's secrets switch (display.services.hidden_route_data):
while it hides secrets, the public websocket messages and HTTP responses say whether and how much an observation scored,
but nothing from which the true position of the photo can be worked out. Organisers keep everything in their own view.
"""

import datetime
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from display.flight_order_and_maps.map_constants import SCALE_200
from display.models import Contest, NavigationTask, TrackAnnotation
from display.services.hidden_route_data import (
    PUBLIC_PHOTO_OBSERVATION_FIELDS,
    public_observation_log_items,
    public_photo_observation,
)
from display.services.photo_observations import finalize_photo_observations
from display.tests import test_photo_observation_api as base

ANSWER_FIELDS = {
    "error_m",
    "error_mm",
    "projected_latitude",
    "projected_longitude",
    "photo_projected_latitude",
    "photo_projected_longitude",
}


class PhotoObservationAnswersHiddenTest(TestCase):
    # The fixtures of the photo observation API tests, without collecting their tests here again
    setUp = base.PhotoObservationApiTest.setUp
    set_now = base.PhotoObservationApiTest.set_now
    set_scale = base.PhotoObservationApiTest.set_scale
    post = base.PhotoObservationApiTest.post
    _leg_length_m = base.PhotoObservationApiTest._leg_length_m
    along_leg = base.PhotoObservationScoringTest.along_leg

    def set_secrets(self, display_secrets: bool):
        NavigationTask.objects.filter(pk=self.navigation_task.pk).update(display_secrets=display_secrets)
        self.navigation_task.refresh_from_db()
        self.contestant.refresh_from_db()

    def make_public(self):
        Contest.objects.filter(pk=self.contest.pk).update(is_public=True)
        NavigationTask.objects.filter(pk=self.navigation_task.pk).update(is_public=True)

    def capture_websocket(self) -> list:
        """Every message sent to a channel group, as (group, message type, decoded data)."""
        sent = []

        def record(_channel_layer, group_key, data):
            inner = data.get("data", {})
            payload = inner.get("data")
            sent.append((group_key, inner.get("type"), json.loads(payload) if isinstance(payload, str) else payload))

        patcher = patch("websocket_channels._group_send", side_effect=record)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sent

    def observation_messages(self, sent):
        return [data for group, kind, data in sent if kind == "photo_observations"]

    def task_url(self, action):
        return (
            f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.navigation_task.pk}/contestants/"
            f"{self.contestant.pk}/{action}/"
        )

    # The websocket message of the crew's observations

    def test_websocket_message_has_no_answer_while_secrets_are_hidden(self):
        self.set_secrets(False)
        self.set_scale(SCALE_200)
        sent = self.capture_websocket()
        self.assertEqual(self.post(self.manager, *self.along_leg(400)).status_code, 201)
        messages = self.observation_messages(sent)
        self.assertTrue(messages)
        group = [g for g, kind, _ in sent if kind == "photo_observations"][0]
        self.assertEqual(group, f"tracking_{self.navigation_task.pk}")
        observation = messages[-1]["photo_observations"][0]
        self.assertEqual(set(observation), set(PUBLIC_PHOTO_OBSERVATION_FIELDS))
        self.assertFalse(ANSWER_FIELDS & set(observation))
        self.assertEqual(observation["photo_name"], "A")
        self.assertTrue(observation["scored"])
        self.assertEqual(observation["score_fraction"], 0.0)
        self.assertEqual(observation["points"], 100.0)

    def test_websocket_message_is_unchanged_while_secrets_are_shown(self):
        self.set_secrets(True)
        self.set_scale(SCALE_200)
        sent = self.capture_websocket()
        self.post(self.manager, *self.along_leg(400))
        observation = self.observation_messages(sent)[-1]["photo_observations"][0]
        self.assertTrue(ANSWER_FIELDS <= set(observation))
        self.assertAlmostEqual(observation["photo_projected_latitude"], self.photo_lat, places=4)
        self.assertAlmostEqual(observation["error_mm"], 2.0, delta=0.1)

    def test_websocket_score_log_and_annotations_have_no_error_while_secrets_are_hidden(self):
        self.set_secrets(False)
        self.set_scale(SCALE_200)
        sent = self.capture_websocket()
        self.post(self.manager, *self.along_leg(400))
        texts = [
            item.get(key)
            for _, kind, data in sent
            if kind in ("annotations", "score_log")
            for list_key in ("annotations", "score_log_entries")
            for item in data.get(list_key, [])
            for key in ("message", "string")
            if item.get(key)
        ]
        self.assertTrue(any("Observation A: marked (score 0)" in text for text in texts), texts)
        self.assertFalse(any("mm from the target" in text for text in texts), texts)

    def test_websocket_score_log_keeps_the_error_while_secrets_are_shown(self):
        self.set_secrets(True)
        self.set_scale(SCALE_200)
        sent = self.capture_websocket()
        self.post(self.manager, *self.along_leg(400))
        texts = [
            item["message"]
            for _, kind, data in sent
            if kind == "score_log"
            for item in data.get("score_log_entries", [])
        ]
        self.assertTrue(any("mm from the target" in text for text in texts), texts)

    def test_websocket_leaves_out_the_annotation_placed_on_a_missed_photo(self):
        self.set_secrets(False)
        sent = self.capture_websocket()
        self.assertEqual(finalize_photo_observations(self.contestant), 1)
        annotation = TrackAnnotation.objects.get(contestant=self.contestant)
        self.assertAlmostEqual(annotation.latitude, self.photo_lat, places=6, msg="stored on the photo itself")
        annotations = [item for _, kind, data in sent if kind == "annotations" for item in data.get("annotations", [])]
        self.assertFalse(any(item["gate"].startswith("OBS ") for item in annotations), annotations)
        entries = [item for _, kind, data in sent if kind == "score_log" for item in data.get("score_log_entries", [])]
        self.assertTrue(any("not marked" in item["message"] for item in entries), "the miss itself is still told")

    # HTTP

    def test_observation_list_has_no_answer_for_everybody_else_while_secrets_are_hidden(self):
        self.make_public()
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        self.set_secrets(False)
        self.set_now(base.START + datetime.timedelta(hours=4))  # registration closed: judging no longer held back
        self.client.logout()
        anonymous = self.client.get(self.url)
        self.assertEqual(anonymous.status_code, 200, anonymous.content)
        self.assertEqual(set(anonymous.json()[0]), set(PUBLIC_PHOTO_OBSERVATION_FIELDS))
        self.client.force_login(self.stranger)
        self.assertFalse(ANSWER_FIELDS & set(self.client.get(self.url).json()[0]))
        self.client.force_login(self.manager)
        self.assertFalse(
            ANSWER_FIELDS & set(self.client.get(self.url).json()[0]), "the ordinary view is the same for organisers"
        )

    def test_organiser_view_of_the_observation_list_keeps_everything(self):
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        self.set_secrets(False)
        self.client.force_login(self.manager)
        response = self.client.get(self.url, {"organiser_view": "true"})
        self.assertEqual(response.status_code, 200, response.content)
        observation = response.json()[0]
        self.assertTrue(ANSWER_FIELDS <= set(observation))
        self.assertAlmostEqual(observation["photo_projected_latitude"], self.photo_lat, places=4)
        self.assertEqual(response["Cache-Control"], "private, no-cache")
        self.client.force_login(self.stranger)
        self.make_public()
        ignored = self.client.get(self.url, {"organiser_view": "true"})
        self.assertFalse(ANSWER_FIELDS & set(ignored.json()[0]), "only for those who may change the contest")

    def test_observation_list_is_unchanged_while_secrets_are_shown(self):
        self.make_public()
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        self.set_now(base.START + datetime.timedelta(hours=4))
        self.client.logout()
        self.assertTrue(ANSWER_FIELDS <= set(self.client.get(self.url).json()[0]))

    def test_manager_registration_answer_keeps_everything(self):
        self.set_secrets(False)
        self.set_scale(SCALE_200)
        response = self.post(self.manager, *self.along_leg(400))
        self.assertTrue(ANSWER_FIELDS <= set(response.json()))

    def score_data(self):
        self.client.logout()
        response = self.client.get(self.task_url("score_data"))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_score_data_has_no_error_nor_the_missed_photo_while_secrets_are_hidden(self):
        self.make_public()
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        self.set_secrets(False)
        data = self.score_data()
        texts = [item["message"] for item in data["score_log_entries"] + data["annotations"]]
        texts += [item["string"] for item in data["score_log_entries"]]
        self.assertTrue(any("Observation A: marked (score 0)" in text for text in texts), texts)
        self.assertFalse(any("mm from the target" in text for text in texts), texts)

    def test_score_data_leaves_out_the_annotation_on_a_missed_photo_while_secrets_are_hidden(self):
        self.make_public()
        finalize_photo_observations(self.contestant)
        self.set_secrets(False)
        data = self.score_data()
        self.assertFalse([item for item in data["annotations"] if item["gate"].startswith("OBS ")])
        self.assertTrue([item for item in data["score_log_entries"] if "not marked" in item["message"]])
        self.set_secrets(True)
        shown = self.score_data()
        self.assertTrue([item for item in shown["annotations"] if item["gate"].startswith("OBS ")])

    def test_score_data_keeps_the_error_while_secrets_are_shown(self):
        self.make_public()
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        data = self.score_data()
        self.assertTrue(any("mm from the target" in item["message"] for item in data["score_log_entries"]))

    def test_gate_times_log_has_no_error_for_everybody_else_while_secrets_are_hidden(self):
        self.make_public()
        self.set_scale(SCALE_200)
        self.post(self.manager, *self.along_leg(400))
        self.set_secrets(False)
        self.client.logout()
        response = self.client.get(self.task_url("gate_times"))
        self.assertEqual(response.status_code, 200, response.content)
        texts = [entry["text"] for entry in response.json()["log"]["OBS A"]]
        self.assertTrue(texts)
        self.assertFalse(any("mm from the target" in text for text in texts), texts)
        self.client.force_login(self.manager)
        organiser = self.client.get(self.task_url("gate_times")).json()
        self.assertTrue(any("mm from the target" in entry["text"] for entry in organiser["log"]["OBS A"]))


class PublicObservationHelpersTest(TestCase):
    hidden = SimpleNamespace(display_secrets=False)
    shown = SimpleNamespace(display_secrets=True)

    def test_observation_keeps_only_the_public_fields_while_hidden(self):
        observation = {field: 1 for field in PUBLIC_PHOTO_OBSERVATION_FIELDS} | {field: 2 for field in ANSWER_FIELDS}
        observation["metres_per_mm"] = 200
        self.assertEqual(set(public_photo_observation(observation, self.hidden)), set(PUBLIC_PHOTO_OBSERVATION_FIELDS))
        self.assertIs(public_photo_observation(observation, self.shown), observation)

    def test_log_items(self):
        items = [
            {
                "gate": "OBS A",
                "message": "Observation A: 12.3 mm from the target (score 0)",
                "string": "OBS A: 100.0 points Observation A: 12.3 mm from the target (score 0)",
            },
            {"gate": "OBS B", "message": "Observation B: not marked", "latitude": 60.0, "longitude": 11.0},
            {"gate": "OBS B", "message": "Observation B: not marked", "points": 100},
            {"gate": "OBS C", "message": "Observation C: out of track"},
            {"gate": "TP1", "message": "passed 12.3 mm from the target"},
        ]
        result = public_observation_log_items(items, self.hidden)
        self.assertEqual(
            result,
            [
                {
                    "gate": "OBS A",
                    "message": "Observation A: marked (score 0)",
                    "string": "OBS A: 100.0 points Observation A: marked (score 0)",
                },
                {"gate": "OBS B", "message": "Observation B: not marked", "points": 100},
                {"gate": "OBS C", "message": "Observation C: out of track"},
                {"gate": "TP1", "message": "passed 12.3 mm from the target"},
            ],
        )
        self.assertIs(public_observation_log_items(items, self.shown), items)

    def test_a_marked_photo_named_like_a_miss_keeps_its_annotation(self):
        items = [
            {
                "gate": "OBS not marked A",
                "message": "OBS not marked A: 100.0 points Observation not marked A: 2.0 mm from the target (score 0)",
                "latitude": 60.0,
                "longitude": 11.0,
            },
            {
                "gate": "OBS not marked A",
                "message": "OBS not marked A: 100.0 points Observation not marked A: out of track",
                "latitude": 60.0,
                "longitude": 11.0,
            },
            {
                "gate": "OBS not marked A",
                "message": "OBS not marked A: 100.0 points Observation not marked A: not marked",
                "latitude": 60.0,
                "longitude": 11.0,
            },
        ]
        result = public_observation_log_items(items, self.hidden)
        self.assertEqual(
            [item["message"] for item in result],
            [
                "OBS not marked A: 100.0 points Observation not marked A: marked (score 0)",
                "OBS not marked A: 100.0 points Observation not marked A: out of track",
            ],
        )
