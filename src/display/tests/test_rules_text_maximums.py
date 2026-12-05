"""
The rules text states a maximum exactly where the calculators apply one: for every sign combination of the rate and the
maximum, the wording is compared with what GateScoreValue.calculate_score and Scorecard.calculate_penalty_zone_score
really return for a stay or an error far beyond any bound.
"""

import datetime
import itertools

from django.test import SimpleTestCase

from display.models import Scorecard
from display.models.scorecard_and_gate_score import GateScoreValue
from display.utilities.task_information import _maximum_phrase, _penalty_zone_cap_sentence

RATES = (3, 0, -3)
MAXIMUMS = (50, 0, -1, -50)
PLANNED = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)


class TestRulesTextMaximums(SimpleTestCase):
    def assert_states_the_calculators_bound(self, text, bound_free_value, result, maximum):
        if result == bound_free_value:
            self.assertNotIn("a maximum of", text)
            self.assertNotIn("capped at", text)
            self.assertTrue("no maximum" in text or "has no maximum" in text, text)
        else:
            # The score was stopped: it is the maximum, and the text names it
            self.assertEqual(maximum, result)
            self.assertIn(f"{maximum:.0f} points", text)

    def test_gate_timing_maximum(self):
        for rate, maximum in itertools.product(RATES, MAXIMUMS):
            with self.subTest(rate=rate, maximum=maximum):
                gate = GateScoreValue(
                    gate_type="tp",
                    graceperiod_before=0,
                    graceperiod_after=0,
                    penalty_per_second=rate,
                    maximum_penalty=maximum,
                )
                late = PLANNED + datetime.timedelta(seconds=1000)
                result = gate.calculate_score(PLANNED, late)
                self.assert_states_the_calculators_bound(_maximum_phrase(rate, maximum), rate * 1000, result, maximum)

    def test_penalty_zone_maximum(self):
        for rate, maximum in itertools.product(RATES, MAXIMUMS):
            with self.subTest(rate=rate, maximum=maximum):
                scorecard = Scorecard(config={})
                scorecard.penalty_zone_grace_time = 0
                scorecard.penalty_zone_penalty_per_second = rate
                scorecard.penalty_zone_maximum = maximum
                result = scorecard.calculate_penalty_zone_score(PLANNED, PLANNED + datetime.timedelta(seconds=1000))
                self.assert_states_the_calculators_bound(
                    _penalty_zone_cap_sentence(scorecard), rate * 1000, result, maximum
                )
