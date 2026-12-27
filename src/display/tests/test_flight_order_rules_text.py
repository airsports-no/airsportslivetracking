"""
The rules summary of the flight order and of "How this task is scored" (display.utilities.task_information) quotes the
scorecard. A maximum of 0 (or below) in the scorecard means that nothing caps the penalty, so the text must not say
"capped at 0 points"; and the text is plain text (the flight order embeds it as a Typst string), never LaTeX.
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from display.calculators.tests.test_score_message_kinds import MessageTestCase
from display.models import Scorecard
from display.utilities.task_information import (
    build_navigation_task_information,
    build_navigation_task_rules_text,
    task_type_display_name,
)
from display.utilities.task_types import (
    AIRSPORTS,
    CIMA_PRECISION_SCORECARD,
    KNOWN_CIRCUIT,
    LEGACY_PRECISION,
    TASK_TYPE_REGISTRY,
)


class TestFlightOrderRulesText(MessageTestCase):
    def rules(self, family=AIRSPORTS, **scorecard_values):
        original = Scorecard.get_originals().filter(calculator=family).first()
        task = self.make_task("legacy_airsports", original)
        for field, value in scorecard_values.items():
            setattr(task.scorecard, field, value)
        task.scorecard.save()
        return build_navigation_task_rules_text(task)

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
        text = build_navigation_task_rules_text(task)
        self.assertIn("with no maximum and missed-gate", text)
        self.assertNotIn("maximum 0 points", text)

    def test_no_latex_in_the_rules_text_of_any_scorecard_or_task_type(self):
        tasks = [self.make_task(None, original) for original in Scorecard.get_originals()]
        tasks += [self.make_task(subtype, self.precision_original) for subtype in TASK_TYPE_REGISTRY]
        self.assertTrue(tasks)
        for task in tasks:
            info = build_navigation_task_information(task)
            texts = [build_navigation_task_rules_text(task)]
            texts += [info["objective"]] + info["summary"] + info["scoring"] + info["penalties"] + info["overrides"]
            for text in texts:
                for markup in ("$", "\\", "^{", "circ}"):
                    self.assertNotIn(markup, text, f"{markup!r} in the rules text of {task.name}: {text}")

    def test_the_degree_sign_is_written_as_it_is(self):
        self.assertIn("beyond 90° for more than", self.rules())


class TestBacktrackingAndTaskTypeInFlightOrder(MessageTestCase):
    """
    2.A1-2.A5 cost a percentage of the task score per backtrack (50% by default). The rules text of the flight order
    said "with 200 points" (the scorecard's flat penalty, which these tasks do not use), and page 1 named the task type
    after the scorecard's family ("Precision").
    """

    def cima_task(self, subtype):
        return self.make_task(subtype, Scorecard.get_originals().get(shortcut_name=CIMA_PRECISION_SCORECARD))

    @staticmethod
    def backtracking_overrides(task) -> list[str]:
        return [line for line in build_navigation_task_information(task)["overrides"] if "Backtracking" in line]

    def test_a_task_type_with_a_percentage_states_the_percentage_not_the_flat_points(self):
        for key, definition in TASK_TYPE_REGISTRY.items():
            if not definition.backtracking_penalty_percentage:
                continue
            with self.subTest(key):
                task = self.cima_task(key)
                (line,) = self.backtracking_overrides(task)
                self.assertIn("with a penalty of 50% of the task score for each backtrack.", line)
                self.assertNotIn("points", line)
                self.assertNotIn("200 points", build_navigation_task_rules_text(task))

    def test_the_percentage_comes_from_the_scorecard(self):
        task = self.cima_task(KNOWN_CIRCUIT)
        task.scorecard.config["backtracking_penalty_percentage"] = 25
        task.scorecard.save()
        (line,) = self.backtracking_overrides(task)
        self.assertIn("with a penalty of 25% of the task score for each backtrack.", line)

    def test_a_percentage_of_zero_chooses_the_flat_points(self):
        task = self.cima_task(KNOWN_CIRCUIT)
        task.scorecard.config["backtracking_penalty_percentage"] = 0
        task.scorecard.backtracking_penalty = 120
        task.scorecard.save()
        (line,) = self.backtracking_overrides(task)
        self.assertTrue(line.endswith("with 120 points."), line)

    def test_a_legacy_task_states_the_flat_points(self):
        task = self.make_task(LEGACY_PRECISION)
        (line,) = self.backtracking_overrides(task)
        self.assertTrue(line.endswith(f"with {task.scorecard.backtracking_penalty:.0f} points."), line)

    def test_a_task_type_that_does_not_detect_backtracking_says_nothing_about_it(self):
        for key, definition in TASK_TYPE_REGISTRY.items():
            if definition.has_backtracking_detection:
                continue
            with self.subTest(key):
                self.assertEqual(self.backtracking_overrides(self.cima_task(key)), [])

    def test_the_task_type_is_named_by_the_task_type(self):
        self.assertEqual(task_type_display_name(self.cima_task(KNOWN_CIRCUIT)), "2.A4 Navigation over a known circuit")
        self.assertEqual(task_type_display_name(self.make_task(LEGACY_PRECISION)), "Precision navigation")
        for key, definition in TASK_TYPE_REGISTRY.items():
            with self.subTest(key):
                self.assertEqual(task_type_display_name(self.cima_task(key)), definition.display_name)


class TestSubtypeLineInRulesText(SimpleTestCase):
    def _text(self, family, subtype):
        info = {
            "family_display_name": family,
            "subtype_display_name": subtype,
            "objective": "Go.",
            "summary": [],
            "scoring": [],
            "penalties": [],
            "overrides": [],
        }
        with patch("display.utilities.task_information.build_navigation_task_information", return_value=info):
            return build_navigation_task_rules_text(None)

    def test_equal_names_give_one_line(self):
        text = self._text("Poker run", "poker Run ")
        self.assertIn("Task family: Poker run", text)
        self.assertNotIn("Task subtype", text)

    def test_different_names_keep_both_lines(self):
        text = self._text("Precision navigation", "2.A2 Precision navigation")
        self.assertIn("Task subtype: 2.A2 Precision navigation", text)
