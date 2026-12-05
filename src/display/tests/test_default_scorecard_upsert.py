"""
A refresh of the default scorecards (createdefaultscores, run by the deployment) completes whatever names exist: the
default is found by its key, the shortcut name, and a display name that another scorecard has is never taken over.
"""

from django.test import TestCase

from display.default_scorecards.create_scorecards import create_scorecards
from display.default_scorecards.default_scorecard_airsport_challenge import NAME, OLD_NAME
from display.default_scorecards.scorecard_upsert import NAME_MAX_LENGTH, rename_copies
from display.models import Scorecard

KEY = "AirSport Challenge"


class TestDefaultScorecardUpsert(TestCase):
    def test_the_original_with_the_old_name_is_renamed_by_its_key(self):
        create_scorecards()
        Scorecard.objects.filter(shortcut_name=KEY).update(name=OLD_NAME)
        create_scorecards()
        create_scorecards()
        self.assertEqual(NAME, Scorecard.objects.get(shortcut_name=KEY).name)
        self.assertEqual(1, Scorecard.objects.filter(name__in=[NAME, OLD_NAME]).count())

    def test_a_new_name_held_by_another_original_is_not_taken_and_nothing_raises(self):
        create_scorecards()
        Scorecard.objects.filter(shortcut_name=KEY).update(name=OLD_NAME)
        stranger = Scorecard.objects.create(name=NAME, shortcut_name="admin-made")

        create_scorecards()
        create_scorecards()

        stranger.refresh_from_db()
        self.assertEqual(NAME, stranger.name)
        self.assertEqual("admin-made", stranger.shortcut_name)
        default = Scorecard.objects.get(shortcut_name=KEY)
        self.assertEqual(OLD_NAME, default.name)
        self.assertEqual(["airsportchallenge"], default.task_type)

    def test_a_new_name_held_by_a_copy_is_not_taken_and_nothing_raises(self):
        create_scorecards()
        default = Scorecard.objects.get(shortcut_name=KEY)
        Scorecard.objects.filter(pk=default.pk).update(name=OLD_NAME)
        copy = default.copy("x")
        Scorecard.objects.filter(pk=copy.pk).update(name=NAME)

        create_scorecards()

        self.assertEqual(NAME, Scorecard.objects.get(pk=copy.pk).name)
        self.assertEqual(OLD_NAME, Scorecard.objects.get(pk=default.pk).name)

    def test_a_missing_default_is_created_under_a_distinct_name_when_its_name_is_taken(self):
        Scorecard.objects.create(name=NAME, shortcut_name="admin-made")
        create_scorecards()
        self.assertEqual(1, Scorecard.objects.filter(shortcut_name=KEY).count())
        self.assertNotEqual(NAME, Scorecard.objects.get(shortcut_name=KEY).name)

    def test_a_copy_whose_new_name_would_be_too_long_is_skipped(self):
        postfix = "p" * (NAME_MAX_LENGTH - len(OLD_NAME) - 1)
        long_name = f"{OLD_NAME}_{postfix}"
        self.assertEqual(NAME_MAX_LENGTH, len(long_name))
        card = Scorecard.objects.create(name=long_name, shortcut_name="long-copy", original=False)
        short = Scorecard.objects.create(name=f"{OLD_NAME}_s", shortcut_name="short-copy", original=False)

        rename_copies(OLD_NAME, NAME)

        self.assertEqual(long_name, Scorecard.objects.get(pk=card.pk).name)
        self.assertEqual(f"{NAME}_s", Scorecard.objects.get(pk=short.pk).name)
