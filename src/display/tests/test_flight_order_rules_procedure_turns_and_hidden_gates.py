"""
The flight order's rules box (build_navigation_task_rules_text, from build_navigation_task_information):

- names the procedure turn penalty from the scorecard when the route has procedure turns the contestant is told of;
- gives the gate width range of the gates the contestant is told of: while the task hides secrets
  (display_secrets off) a secret gate's width must not show, since the flight order is handed to the contestant.
"""

import datetime

from django.test import TestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import (
    get_default_scorecard as get_precision_scorecard,
)
from display.models import Contest, NavigationTask, Route
from display.utilities.gate_definitions import DUMMY, FINISHPOINT, SECRETPOINT, STARTINGPOINT, TURNPOINT
from display.utilities.task_information import build_navigation_task_information, build_navigation_task_rules_text
from display.waypoint import Waypoint


def make_waypoint(
    gate_type: str, name: str, width: float = 1.0, procedure_turn: bool = False, position=(0.0, 0.0)
) -> Waypoint:
    waypoint = Waypoint(name)
    waypoint.type = gate_type
    waypoint.width = width
    waypoint.is_procedure_turn = procedure_turn
    waypoint.latitude, waypoint.longitude = position
    return waypoint


class TestFlightOrderRulesProcedureTurnsAndHiddenGates(TestCase):
    def setUp(self):
        self.contest = Contest.objects.create(
            name="Rules box test contest",
            start_time=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc),
        )

    def _make_navigation_task(self, waypoints, display_secrets=True) -> NavigationTask:
        route = Route.objects.create(name="test route", waypoints=waypoints)
        return NavigationTask.create(
            name="test task",
            contest=self.contest,
            route=route,
            original_scorecard=get_precision_scorecard(),
            start_time=datetime.datetime(2026, 1, 1, 6, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 1, 1, 16, tzinfo=datetime.timezone.utc),
            display_secrets=display_secrets,
        )

    def _overrides(self, navigation_task) -> list[str]:
        return build_navigation_task_information(navigation_task)["overrides"]

    def test_procedure_turn_penalty_is_named_when_the_route_has_procedure_turns(self):
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP"),
                make_waypoint(TURNPOINT, "TP1", procedure_turn=True),
                make_waypoint(FINISHPOINT, "FP"),
            ]
        )
        penalty = navigation_task.scorecard.get_procedure_turn_penalty_for_gate_type(TURNPOINT)

        lines = [line for line in self._overrides(navigation_task) if "procedure turn" in line]

        self.assertEqual(len(lines), 1, self._overrides(navigation_task))
        self.assertIn(f"penalty of {penalty:.0f} points", lines[0])
        self.assertIn("procedure turn", build_navigation_task_rules_text(navigation_task))

    def test_no_procedure_turn_line_without_procedure_turns(self):
        navigation_task = self._make_navigation_task(
            [make_waypoint(STARTINGPOINT, "SP"), make_waypoint(TURNPOINT, "TP1"), make_waypoint(FINISHPOINT, "FP")]
        )

        self.assertFalse(any("procedure turn" in line for line in self._overrides(navigation_task)))

    def test_hidden_secret_gate_width_does_not_show_in_the_gate_width_range(self):
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP", width=1.0, position=(60.0, 10.0)),
                make_waypoint(SECRETPOINT, "SC1", width=0.54, position=(60.05, 10.1)),
                make_waypoint(TURNPOINT, "TP1", width=1.0, position=(60.1, 10.0)),
                make_waypoint(DUMMY, "D1", width=0.0, position=(60.15, 10.0)),
                make_waypoint(FINISHPOINT, "FP", width=1.0, position=(60.2, 10.0)),
            ],
            display_secrets=False,
        )

        rules = build_navigation_task_rules_text(navigation_task)

        self.assertIn("Gate width is currently 1.00 NM.", rules)
        self.assertNotIn("0.54", rules)

    def test_shown_secret_gate_width_counts_in_the_gate_width_range(self):
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP", width=1.0),
                make_waypoint(SECRETPOINT, "SC1", width=0.54),
                make_waypoint(TURNPOINT, "TP1", width=1.0),
                make_waypoint(FINISHPOINT, "FP", width=1.0),
            ],
            display_secrets=True,
        )

        rules = build_navigation_task_rules_text(navigation_task)

        self.assertIn("Gate width currently ranges between 0.54 and 1.00 NM.", rules)

    def test_procedure_turn_at_a_hidden_gate_is_not_mentioned(self):
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP", position=(60.0, 10.0)),
                make_waypoint(SECRETPOINT, "SC1", procedure_turn=True, position=(60.1, 10.0)),
                make_waypoint(FINISHPOINT, "FP", position=(60.0, 10.1)),
            ],
            display_secrets=False,
        )

        self.assertFalse(any("procedure turn" in line for line in self._overrides(navigation_task)))

    def test_procedure_turn_follows_the_public_route_while_secrets_are_hidden(self):
        # SP -> secret -> TP -> FP: TP keeps the procedure turn of the turn after the secret gate, but the route the
        # contestant is told of (SP -> TP -> FP) runs straight through TP
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP", position=(60.0, 10.0)),
                make_waypoint(SECRETPOINT, "SC1", position=(60.05, 10.3)),
                make_waypoint(TURNPOINT, "TP1", procedure_turn=True, position=(60.1, 10.0)),
                make_waypoint(FINISHPOINT, "FP", position=(60.2, 10.0)),
            ],
            display_secrets=False,
        )

        self.assertFalse(any("procedure turn" in line for line in self._overrides(navigation_task)))

    def test_procedure_turn_of_the_public_route_is_named_while_secrets_are_hidden(self):
        # Without the secret gate the route turns back at TP: a procedure turn the stored flag does not have
        navigation_task = self._make_navigation_task(
            [
                make_waypoint(STARTINGPOINT, "SP", position=(60.0, 10.0)),
                make_waypoint(SECRETPOINT, "SC1", position=(60.15, 10.3)),
                make_waypoint(TURNPOINT, "TP1", procedure_turn=False, position=(60.1, 10.0)),
                make_waypoint(FINISHPOINT, "FP", position=(60.0, 10.05)),
            ],
            display_secrets=False,
        )

        self.assertTrue(any("procedure turn" in line for line in self._overrides(navigation_task)))
