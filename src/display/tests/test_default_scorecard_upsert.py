"""
A refresh of the default scorecards (createdefaultscores, run by the deployment) completes whatever names exist: the
default is found by its key, the shortcut name, and a display name that another scorecard has is never taken over.
"""

import importlib
import pkgutil

from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from display.default_scorecards.create_scorecards import DEFAULT_SCORECARD_BUILDERS, create_scorecards
from display.default_scorecards.default_scorecard_airsport_challenge import NAME, OLD_NAME
from display.default_scorecards.scorecard_upsert import NAME_MAX_LENGTH, rename_copies
from display.models import Scorecard
from display.utilities import task_types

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


def _snapshot():
    return {card["id"]: card for card in Scorecard.objects.order_by("pk").values()}


def _clean_database():
    Scorecard.objects.all().delete()


class TestEveryDefaultScorecardIsRefreshedByItsKey(TestCase):
    def setUp(self):
        _clean_database()
        call_command("createdefaultscores")
        # key -> display name of every default, as the builders make them on an empty database
        self.defaults = {card.shortcut_name: card.name for card in Scorecard.objects.all()}

    def test_every_builder_in_the_package_is_registered(self):
        import display.default_scorecards as package

        registered = {(builder.__module__, builder.__name__) for builder in DEFAULT_SCORECARD_BUILDERS}
        found = set()
        for module_info in pkgutil.iter_modules(package.__path__):
            if not module_info.name.startswith("default_scorecard_"):
                continue
            module = importlib.import_module(f"{package.__name__}.{module_info.name}")
            for attribute, value in vars(module).items():
                if callable(value) and getattr(value, "__module__", None) == module.__name__:
                    if attribute == "get_default_scorecard" or attribute.endswith("_scorecard"):
                        if not attribute.startswith("_"):
                            found.add((module.__name__, attribute))
        self.assertEqual(set(), found - registered, "a builder is missing from DEFAULT_SCORECARD_BUILDERS")
        self.assertEqual(len(DEFAULT_SCORECARD_BUILDERS), len(registered))

    def test_every_default_has_its_own_key_and_name(self):
        cards = list(Scorecard.objects.all())
        self.assertEqual(len(DEFAULT_SCORECARD_BUILDERS), len(cards))
        self.assertTrue(all(card.shortcut_name for card in cards))
        self.assertEqual(len(cards), len(self.defaults))
        self.assertEqual(len(cards), len({card.name for card in cards}))
        self.assertTrue(all(card.original for card in cards))

    def test_a_second_run_changes_nothing(self):
        before = _snapshot()
        create_scorecards()
        self.assertEqual(before, _snapshot())

    def test_a_scorecard_with_the_name_of_a_default_does_not_stop_the_refresh(self):
        for key, name in self.defaults.items():
            with self.subTest(key=key):
                _clean_database()
                stranger = Scorecard.objects.create(name=name, shortcut_name="admin-made")
                before = Scorecard.objects.filter(pk=stranger.pk).values().get()

                call_command("createdefaultscores")
                call_command("createdefaultscores")

                self.assertEqual(before, Scorecard.objects.filter(pk=stranger.pk).values().get())
                self.assertEqual(1, Scorecard.objects.filter(shortcut_name=key).count())
                self.assertEqual(len(self.defaults), Scorecard.objects.exclude(pk=stranger.pk).count())

    def test_a_scorecard_with_every_default_name_does_not_stop_the_refresh(self):
        _clean_database()
        strangers = [
            Scorecard.objects.create(name=name, shortcut_name=f"admin-made-{index}")
            for index, name in enumerate(self.defaults.values())
        ]
        before = {card.pk: Scorecard.objects.filter(pk=card.pk).values().get() for card in strangers}

        call_command("createdefaultscores")

        for pk, row in before.items():
            self.assertEqual(row, Scorecard.objects.filter(pk=pk).values().get())
        self.assertEqual(set(self.defaults), set(Scorecard.objects.exclude(pk__in=before).values_list("shortcut_name", flat=True)))
        self._assert_every_task_type_finds_its_scorecard()

    def test_the_default_of_every_task_type_is_found_after_a_refresh(self):
        self._assert_every_task_type_finds_its_scorecard()

    def _assert_every_task_type_finds_its_scorecard(self):
        # The code path of the task dialog (ScorecardViewSet.choices / explanation): originals by key and family.
        originals = list(Scorecard.get_originals())
        for definition in task_types._DEFINITIONS:
            with self.subTest(task_type=definition.key):
                key = definition.scorecard_shortcut_name or task_types.DEFAULT_SCORECARD_SHORTCUT_NAMES.get(
                    definition.coarse_family
                )
                if key:
                    self.assertEqual(1, Scorecard.get_originals().filter(shortcut_name=key).count())
                offered = [
                    card
                    for card in originals
                    if definition.coarse_family in card.task_type
                    and task_types.scorecard_suits_task_subtype(card.shortcut_name, definition.key)
                ]
                self.assertTrue(offered, "no scorecard is offered")

    def test_a_default_with_an_old_name_gets_the_current_name_when_it_is_free(self):
        for key, name in self.defaults.items():
            with self.subTest(key=key):
                Scorecard.objects.filter(shortcut_name=key).update(name="Old name of " + name)
                call_command("createdefaultscores")
                self.assertEqual(name, Scorecard.objects.get(shortcut_name=key).name)
        self.assertEqual(len(self.defaults), Scorecard.objects.count())


class TestAdoptionOfAScorecardWithAnOldName(TestCase):
    """The rename-by-name steps the builders had: an original with an old name and no key becomes the default."""

    CASES = [
        # builder module, key, old name, new name
        ("default_scorecard_airsports", "Air Sports Race", "Airsports", "Air Sports Race"),
        ("default_scorecard_poker_run", "Pilot Poker Run", "Poker run", "Pilot Poker Run"),
        ("default_scorecard_nordic_asr", "Nordic Air Sports Race", "nordicasr", "Nordic Air Sports Race"),
        ("default_scorecard_airsport_challenge", "AirSport Challenge", "Airsports Challenge 2023", NAME),
        ("default_scorecard_airsport_challenge", "AirSport Challenge", "AirSport Challenge 2023", NAME),
        ("default_scorecard_airsport_challenge", "AirSport Challenge", OLD_NAME, NAME),
    ]

    def _builder(self, module):
        return importlib.import_module(f"display.default_scorecards.{module}").get_default_scorecard

    def test_an_original_with_the_old_name_and_no_key_is_adopted(self):
        for module, key, old, new in self.CASES:
            with self.subTest(module=module, old=old):
                _clean_database()
                legacy = Scorecard.objects.create(name=old)  # the model's default key
                self._builder(module)()
                self.assertEqual(1, Scorecard.objects.count())
                legacy.refresh_from_db()
                self.assertEqual((key, new), (legacy.shortcut_name, legacy.name))
                self._builder(module)()
                self.assertEqual(1, Scorecard.objects.count())

    def test_adoption_keeps_the_old_name_when_the_new_one_is_taken(self):
        for module, key, old, new in self.CASES:
            with self.subTest(module=module, old=old):
                _clean_database()
                legacy = Scorecard.objects.create(name=old)
                stranger = Scorecard.objects.create(name=new, shortcut_name="admin-made")
                before = Scorecard.objects.filter(pk=stranger.pk).values().get()
                self._builder(module)()
                legacy.refresh_from_db()
                self.assertEqual((key, old), (legacy.shortcut_name, legacy.name))
                self.assertEqual(before, Scorecard.objects.filter(pk=stranger.pk).values().get())
                self.assertEqual(2, Scorecard.objects.count())

    def test_an_old_named_scorecard_is_left_alone_when_the_key_exists(self):
        for module, key, old, new in self.CASES:
            with self.subTest(module=module, old=old):
                _clean_database()
                self._builder(module)()
                stranger = Scorecard.objects.create(name=old, shortcut_name="admin-made")
                before = Scorecard.objects.filter(pk=stranger.pk).values().get()
                self._builder(module)()
                self.assertEqual(before, Scorecard.objects.filter(pk=stranger.pk).values().get())
                self.assertEqual(1, Scorecard.objects.filter(shortcut_name=key).count())

    def test_an_old_named_scorecard_with_another_key_is_not_adopted(self):
        for module, key, old, new in self.CASES:
            with self.subTest(module=module, old=old):
                _clean_database()
                stranger = Scorecard.objects.create(name=old, shortcut_name="admin-made")
                self._builder(module)()
                stranger.refresh_from_db()
                self.assertEqual("admin-made", stranger.shortcut_name)
                self.assertEqual(1, Scorecard.objects.filter(shortcut_name=key).count())


class TestOverlappingRefreshes(TestCase):
    def test_a_default_created_between_the_lookup_and_the_insert_is_updated_not_raised_over(self):
        from display.default_scorecards import scorecard_upsert
        from display.default_scorecards.scorecard_upsert import upsert_default_scorecard

        existing = Scorecard.objects.create(name="Raced default", shortcut_name="raced-key", backtracking_penalty=1)
        real = scorecard_upsert._find_by_key
        calls = []

        def first_lookup_misses(shortcut_name):
            calls.append(shortcut_name)
            return None if len(calls) == 1 else real(shortcut_name)

        with mock.patch.object(scorecard_upsert, "_find_by_key", side_effect=first_lookup_misses):
            card, created = upsert_default_scorecard(
                "Raced default", {"shortcut_name": "raced-key", "backtracking_penalty": 7}
            )

        self.assertFalse(created)
        self.assertEqual(existing.pk, card.pk)
        self.assertEqual(1, Scorecard.objects.filter(shortcut_name="raced-key").count())
        self.assertEqual(7, Scorecard.objects.get(pk=existing.pk).backtracking_penalty)

    def test_a_candidate_that_gained_a_key_before_it_was_locked_is_not_adopted(self):
        from display.default_scorecards import scorecard_upsert
        from display.default_scorecards.scorecard_upsert import upsert_default_scorecard

        legacy = Scorecard.objects.create(name="Old default name")
        real = scorecard_upsert._find_adoption_candidate

        def candidate_then_edit(old_names):
            found = real(old_names)
            Scorecard.objects.filter(pk=found.pk).update(shortcut_name="admin-made")
            return found

        with mock.patch.object(scorecard_upsert, "_find_adoption_candidate", side_effect=candidate_then_edit):
            card, created = upsert_default_scorecard(
                "New default name", {"shortcut_name": "adopt-key"}, old_names=("Old default name",)
            )

        self.assertTrue(created)
        self.assertNotEqual(legacy.pk, card.pk)
        legacy.refresh_from_db()
        self.assertEqual(("Old default name", "admin-made"), (legacy.name, legacy.shortcut_name))
