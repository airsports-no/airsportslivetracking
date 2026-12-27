"""
The live map's score log for a turnpoint hunt (2.A6). Everything a hunt pilot scores is an achievement logged as
information (targets, time gates, the sequence bonus), and the map was only sent the anomalies: the replay added up an
empty log, ranked every hunt pilot 0 and said "Nothing has been scored yet", while the server had the real scores. The
map now gets the same entries in real time (websocket) and in a replay (score data), and they add up to the pilot's raw
quality.
"""

import json
from unittest.mock import MagicMock

from django.test import TestCase

from display.calculators.gate_calculator import (
    TURNPOINT_HUNT_SEQUENCE_BONUS_SCORE_TYPE,
    TURNPOINT_HUNT_TARGET_VALUE_SCORE_TYPE,
    TURNPOINT_HUNT_TIME_GATE_VALUE_SCORE_TYPE,
)
from display.calculators.tests.test_simulated_cima_hunt_flights import build
from display.models import ContestantTrack
from display.services.gate_results import gate_results_for
from display.utilities.task_types import TURNPOINT_HUNT
from display.viewsets import generate_score_data
from websocket_channels import WebsocketFacade


class TestHuntScoreLogOnTheMap(TestCase):
    def setUp(self):
        self.task = build(TURNPOINT_HUNT)
        self.task.run(self.task.generate_track([]))
        self.contestant = self.task.contestant
        self.track = ContestantTrack.objects.get(contestant=self.contestant)

    def websocket_entries(self) -> list[dict]:
        facade = WebsocketFacade.__new__(WebsocketFacade)
        facade._safe_group_send = MagicMock()
        facade.transmit_score_log_entry(self.contestant, immediate=True)
        message = facade._safe_group_send.call_args.args[1]
        return json.loads(message["data"]["data"])["score_log_entries"]

    def test_the_score_data_has_what_the_pilot_earned_and_it_adds_up_to_the_raw_quality(self):
        entries = generate_score_data(self.contestant.pk)["score_log_entries"]

        score_types = {entry["score_type"] for entry in entries}
        self.assertIn(TURNPOINT_HUNT_TARGET_VALUE_SCORE_TYPE, score_types)
        self.assertIn(TURNPOINT_HUNT_TIME_GATE_VALUE_SCORE_TYPE, score_types)
        self.assertIn(TURNPOINT_HUNT_SEQUENCE_BONUS_SCORE_TYPE, score_types)
        # What the replay adds up (utils/taskScore.ts replayTaskScores) is the server's raw quality.
        added_up = (self.track.quality_start or 0) + sum(
            entry["points"] for entry in entries if entry["score_kind"] != "percentage_penalty"
        )
        self.assertGreater(self.track.raw_quality, 0)
        self.assertAlmostEqual(self.track.raw_quality, added_up)

    def test_real_time_and_replay_get_the_same_entries(self):
        replay = generate_score_data(self.contestant.pk)["score_log_entries"]
        self.assertEqual(
            sorted(entry["id"] for entry in replay), sorted(entry["id"] for entry in self.websocket_entries())
        )

    def test_the_sequence_bonus_is_not_the_last_gates_result(self):
        results = {result["gate"]: result for result in gate_results_for(self.contestant)}
        last = results["CP3"]
        self.assertEqual(200.0, last["points"])
        self.assertLessEqual(abs(last["offset_seconds"]), 1)
