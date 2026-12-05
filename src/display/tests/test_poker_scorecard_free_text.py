"""
Copies of the poker run scorecard (one per task) that still have the old default text get the new one; customised
copies are left alone.
"""

from django.test import TestCase

from display.default_scorecards.create_scorecards import create_scorecards
from display.default_scorecards.default_scorecard_poker_run import FREE_TEXT, OLD_FREE_TEXT
from display.models import Scorecard


class TestPokerScorecardFreeText(TestCase):
    def test_copies_with_the_old_text_are_updated_and_customised_ones_are_not(self):
        create_scorecards()
        original = Scorecard.objects.get(name="Pilot Poker Run", original=True)
        self.assertEqual(FREE_TEXT, original.free_text)
        old = original.copy("old")
        customised = original.copy("customised")
        current = original.copy("current")
        Scorecard.objects.filter(pk=old.pk).update(free_text=OLD_FREE_TEXT)
        Scorecard.objects.filter(pk=customised.pk).update(free_text=OLD_FREE_TEXT + "<p>Our own rule.</p>")

        create_scorecards()
        create_scorecards()

        self.assertEqual(FREE_TEXT, Scorecard.objects.get(pk=old.pk).free_text)
        self.assertEqual(OLD_FREE_TEXT + "<p>Our own rule.</p>", Scorecard.objects.get(pk=customised.pk).free_text)
        self.assertEqual(FREE_TEXT, Scorecard.objects.get(pk=current.pk).free_text)
