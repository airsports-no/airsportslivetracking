"""
The task type is spelled "Air Sports Challenge". Scorecards (originals and the per-task copies) that still carry exactly
the old default name are renamed by create_scorecards; customised names and the shortcut names (the keys) are not.
"""

from django.test import TestCase

from display.default_scorecards.create_scorecards import create_scorecards
from display.models import Scorecard
from display.utilities.task_types import AIRSPORT_CHALLENGE, DEFAULT_SCORECARD_SHORTCUT_NAMES

OLD_2025 = "Air Sport Challenge 2025 (Annex 9)"
NEW_2025 = "Air Sports Challenge 2025 (Annex 9)"
OLD_2023 = "Air Sport Challenge 2023"
NEW_2023 = "Air Sports Challenge 2023"


class TestAirSportsChallengeScorecardNames(TestCase):
    def test_originals_and_copies_with_the_old_name_are_renamed_and_customised_ones_are_not(self):
        create_scorecards()
        original = Scorecard.objects.get(name=NEW_2025, original=True)
        old_2023 = Scorecard.objects.get(name=NEW_2023, original=True)
        shortcut = original.shortcut_name
        copy = original.copy("task1")
        customised = original.copy("task2")
        # The state before the rename: old names on the originals and on one copy
        Scorecard.objects.filter(pk=original.pk).update(name=OLD_2025)
        Scorecard.objects.filter(pk=old_2023.pk).update(name=OLD_2023)
        Scorecard.objects.filter(pk=copy.pk).update(name=f"{OLD_2025}_task1")
        Scorecard.objects.filter(pk=customised.pk).update(name="Our own challenge scorecard")

        create_scorecards()
        create_scorecards()

        original.refresh_from_db()
        self.assertEqual(NEW_2025, original.name)
        self.assertEqual(shortcut, original.shortcut_name)
        self.assertEqual(1, Scorecard.objects.filter(shortcut_name=shortcut).count())
        self.assertEqual(NEW_2023, Scorecard.objects.get(pk=old_2023.pk).name)
        self.assertEqual(f"{NEW_2025}_task1", Scorecard.objects.get(pk=copy.pk).name)
        self.assertEqual("Our own challenge scorecard", Scorecard.objects.get(pk=customised.pk).name)
        self.assertFalse(Scorecard.objects.filter(name__startswith="Air Sport Challenge").exists())

    def test_the_default_scorecard_of_the_task_type_is_still_found(self):
        create_scorecards()
        found = Scorecard.get_originals().get(shortcut_name=DEFAULT_SCORECARD_SHORTCUT_NAMES[AIRSPORT_CHALLENGE])
        self.assertEqual(NEW_2025, found.name)
