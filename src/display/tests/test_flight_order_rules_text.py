"""
The rules summary of the flight order and of "How this task is scored" (display.utilities.task_information) quotes the
scorecard. A maximum of 0 (or below) in the scorecard means that nothing caps the penalty, so the text must not say
"capped at 0 points".
"""

from display.calculators.tests.test_score_message_kinds import MessageTestCase
from display.models import Scorecard
from display.utilities.task_information import build_navigation_task_information
from display.utilities.task_types import AIRSPORTS


def rules_text(task):
    info = build_navigation_task_information(task)
    return " ".join(info["summary"] + info["scoring"] + info["penalties"] + info["overrides"])


class TestFlightOrderRulesText(MessageTestCase):
    def rules(self, family=AIRSPORTS, **scorecard_values):
        original = Scorecard.get_originals().filter(calculator=family).first()
        task = self.make_task("legacy_airsports", original)
        for field, value in scorecard_values.items():
            setattr(task.scorecard, field, value)
        task.scorecard.save()
        return rules_text(task)

    def test_a_penalty_zone_maximum_of_zero_is_no_cap(self):
        for value in (0, -1):
            text = self.rules(penalty_zone_maximum=value)
            self.assertNotIn("capped at", text)
            self.assertIn("A penalty zone has no maximum penalty.", text)

    def test_a_positive_penalty_zone_maximum_is_stated(self):
        self.assertIn("Each penalty zone is capped at 50 points.", self.rules(penalty_zone_maximum=50))

    def test_a_corridor_maximum_of_zero_is_not_stated(self):
        self.assertNotIn("Maximum corridor penalty", self.rules(corridor_maximum_penalty=0))
        self.assertIn("Maximum corridor penalty is 40 points", self.rules(corridor_maximum_penalty=40))

    def test_a_gate_maximum_of_zero_is_no_maximum(self):
        original = Scorecard.get_originals().filter(calculator=AIRSPORTS).first()
        task = self.make_task("legacy_airsports", original)
        task.scorecard.config["gates"]["tp"]["maximum_penalty"] = 0
        task.scorecard.save()
        text = rules_text(task)
        self.assertIn("with no maximum and missed-gate", text)
        self.assertNotIn("maximum 0 points", text)
