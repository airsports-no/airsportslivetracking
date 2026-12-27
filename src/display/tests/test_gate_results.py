"""
gate_results_for: each gate of the route with how it went, for the live map's flight list, gates table and replay.
"""

import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from display.services.gate_results import gate_results_for
from display.utilities.task_types import CURVE_NAVIGATION_TIME_ESTIMATION, PRECISION_NAVIGATION

T0 = datetime.datetime(2026, 10, 24, 12, 0, tzinfo=datetime.timezone.utc)


def at(seconds):
    return T0 + datetime.timedelta(seconds=seconds)


def waypoint(name, type_, time_check):
    return SimpleNamespace(name=name, type=type_, time_check=time_check, on_curved_segment=False)


def entry(gate, message, points=0.0, planned=None, actual=None, score_type=""):
    return SimpleNamespace(
        gate=gate, message=message, points=points, planned=planned, actual=actual, score_type=score_type
    )


def contestant(planned, actual, entries):
    c = MagicMock()
    c.gate_times = planned
    c.gate_times_actual = actual
    c.scorelogentry_set.order_by.return_value = entries
    return c


ROUTE = [
    waypoint("SP", "sp", True),
    waypoint("TP1", "tp", False),
    waypoint("SC1", "secret", True),
    waypoint("TP2", "tp", False),
    waypoint("Dummy", "dummy", False),
    waypoint("FP", "fp", True),
]


class TestGateResults(TestCase):
    def results(self, planned, actual, entries, display_secrets=True, task_subtype=None):
        c = contestant(planned, actual, entries)
        c.navigation_task.display_secrets = display_secrets
        c.navigation_task.task_subtype = task_subtype
        with patch("display.services.gate_results.get_effective_route_waypoints", return_value=ROUTE):
            return {r["gate"]: r for r in gate_results_for(c)}

    def test_a_task_that_hides_secrets_does_not_send_them(self):
        planned = {"SP": at(0), "SC1": at(450)}
        actual = {"SP": at(0), "SC1": at(452)}
        entries = [entry("SC1", "passing gate (+2 s)", 0.0, planned=at(450), actual=at(452))]
        self.assertIn("SC1", self.results(planned, actual, entries))
        self.assertNotIn("SC1", self.results(planned, actual, entries, display_secrets=False))

    def test_several_timing_entries_at_a_gate_add_up(self):
        entries = [
            entry("SP", "passing gate (+3 s)", 3.0, planned=at(0), actual=at(3)),
            entry("SP", "passing gate (+5 s)", 5.0, planned=at(0), actual=at(5)),
        ]
        result = self.results({"SP": at(0)}, {"SP": at(5)}, entries)["SP"]
        self.assertEqual(result["points"], 8.0)
        self.assertEqual(result["offset_seconds"], 5)

    def test_timed_untimed_and_missed_gates(self):
        planned = {"SP": at(0), "TP1": at(300), "SC1": at(450), "TP2": at(600), "FP": at(900)}
        actual = {"SP": at(3), "TP1": at(310), "SC1": at(452), "FP": at(870)}
        entries = [
            entry("SP", "passing gate (+3 s)", 3.0, planned=at(0), actual=at(3)),
            entry("TP1", "passing gate (no time check) (+10 s)", planned=at(300), actual=at(310)),
            entry("SC1", "passing gate (+2 s)", 0.0, planned=at(450), actual=at(452)),
            entry("TP2", "missing gate", 100.0),
            entry("FP", "passing gate (-30 s)", 84.0, planned=at(900), actual=at(870)),
        ]
        results = self.results(planned, actual, entries)
        self.assertNotIn("Dummy", results)  # never crossed
        self.assertEqual(results["SP"]["offset_seconds"], 3)
        self.assertEqual(results["SP"]["points"], 3.0)
        # No time check: crossed, but no offset
        self.assertIsNone(results["TP1"]["offset_seconds"])
        self.assertIsNone(results["TP1"]["planned"])  # no required time where the time does not score
        self.assertEqual(results["SP"]["planned"], at(0).isoformat())
        self.assertFalse(results["TP1"]["missed"])
        self.assertIsNotNone(results["TP1"]["actual"])
        # A secret gate is there, marked, for the map to hide
        self.assertTrue(results["SC1"]["hidden"])
        self.assertFalse(results["SP"]["hidden"])
        self.assertTrue(results["TP2"]["missed"])
        self.assertEqual(results["TP2"]["points"], 100.0)
        self.assertEqual(results["FP"]["offset_seconds"], -30)

    def test_a_hidden_gate_whose_time_never_scores_has_no_time_check(self):
        # 2.A1: a hidden gate only earns its share of Qh, its time does not score although the gate has a time check.
        # It shows no required time and no offset, and a missed one is still missed and keeps its points.
        planned = {"SP": at(0), "SC1": at(450), "FP": at(900)}
        actual = {"SP": at(0), "FP": at(901)}
        entries = [entry("SC1", "missing gate", -250.0)]
        for task_subtype, timed in (
            (CURVE_NAVIGATION_TIME_ESTIMATION, False),
            (PRECISION_NAVIGATION, True),
            (None, True),
        ):
            with self.subTest(task_subtype=task_subtype):
                results = self.results(planned, actual, entries, task_subtype=task_subtype)
                self.assertEqual(results["SC1"]["time_check"], timed)
                self.assertEqual(results["SC1"]["planned"], at(450).isoformat() if timed else None)
                self.assertTrue(results["SC1"]["missed"])
                self.assertEqual(results["SC1"]["points"], -250.0)
                # Only the hidden gates: the other gates keep their own time check.
                self.assertTrue(results["FP"]["time_check"])
                self.assertEqual(results["FP"]["offset_seconds"], 1)

        crossed = self.results(
            planned,
            {"SC1": at(452)},
            [entry("SC1", "passing gate (no time check)", planned=at(450), actual=at(452))],
            task_subtype=CURVE_NAVIGATION_TIME_ESTIMATION,
        )["SC1"]
        self.assertIsNone(crossed["offset_seconds"])
        self.assertIsNotNone(crossed["actual"])

    def test_adaptive_start_is_on_time_by_definition(self):
        # The crossing sets the start minute: the result's own times say 0 s, whatever the plan said before.
        planned = {"SP": at(-30), "FP": at(900)}
        actual = {"SP": at(0)}
        entries = [entry("SP", "adaptive start set (0 s)", planned=at(0), actual=at(0))]
        results = self.results(planned, actual, entries)
        self.assertEqual(results["SP"]["offset_seconds"], 0)
        self.assertIsNone(results["FP"]["actual"])
        self.assertFalse(results["FP"]["missed"])  # not reached yet, not missed

    def test_a_gate_missed_while_outside_the_corridor_scores_nothing(self):
        results = self.results({"TP1": at(300)}, {}, [entry("TP1", "missed TP1 while outside corridor")])
        self.assertTrue(results["TP1"]["missed"])
        self.assertEqual(results["TP1"]["points"], 0)

    def test_a_hunt_sequence_bonus_is_not_the_last_gates_result(self):
        # 2.A6: the bonus is logged on the last gate at the end of the flight, with that gate's planned time and the time
        # of the end. It is not the gate's points nor its offset: CP3 crossed on time is +200 and 0 s, not +450 and +60 s.
        planned = {"SP": at(0), "FP": at(600)}
        actual = {"SP": at(0), "FP": at(600)}
        entries = [
            entry(
                "FP",
                "time gate crossed 0 s late",
                200.0,
                planned=at(600),
                actual=at(600),
                score_type="turnpoint_hunt_time_gate_value",
            ),
            entry(
                "FP",
                "full declared sequence achieved",
                250.0,
                planned=at(600),
                actual=at(660),
                score_type="turnpoint_hunt_sequence_bonus",
            ),
        ]
        finish = self.results(planned, actual, entries)["FP"]
        self.assertEqual(0, finish["offset_seconds"])
        self.assertEqual(200.0, finish["points"])

    def test_a_deadline_penalty_on_a_gate_is_not_the_gates_offset(self):
        planned = {"SP": at(0), "FP": at(600)}
        actual = {"SP": at(0), "FP": at(605)}
        entries = [
            entry("FP", "passing gate (+5 s)", 0.0, planned=at(600), actual=at(605)),
            entry(
                "FP",
                "fuel endurance exceeded",
                -100.0,
                planned=at(300),
                actual=at(605),
                score_type="limited_fuel_deadline_exceeded",
            ),
        ]
        finish = self.results(planned, actual, entries)["FP"]
        self.assertEqual(5, finish["offset_seconds"])
        self.assertEqual(0.0, finish["points"])


class TestScoreLogBroadcast(TestCase):
    def test_the_log_entries_go_out_even_if_the_gate_results_cannot_be_built(self):
        from websocket_channels import WebsocketFacade

        contestant = MagicMock()
        contestant.navigation_task.pk = 5
        contestant.scorelogentry_set.filter.return_value = []
        facade = WebsocketFacade.__new__(WebsocketFacade)
        facade._safe_group_send = MagicMock()
        with (
            patch("display.services.gate_results.gate_results_for", side_effect=RuntimeError("no route")),
            patch("websocket_channels.generate_contestant_data_block", return_value={"score_log_entries": []}),
        ):
            facade.transmit_score_log_entry(contestant)  # must not raise
        facade._safe_group_send.assert_called_once()
        message = facade._safe_group_send.call_args.args[1]["data"]
        self.assertEqual(message["type"], "score_log")
        self.assertNotIn("gate_results", message["data"])


class TestHiddenGatesStayOnTheServer(TestCase):
    def block(self, display_secrets):
        from websocket_channels import generate_contestant_data_block

        c = MagicMock(adaptive_start=True, gate_times={"SP": 1, "SC1": 2})
        c.navigation_task.display_secrets = display_secrets
        with patch("display.services.gate_results.get_effective_route_waypoints", return_value=ROUTE):
            return generate_contestant_data_block(
                c,
                annotations=[{"gate": "SC1", "gate_type": "secret"}, {"gate": "SP", "gate_type": "sp"}],
                log_entries=[{"gate": "SC1"}, {"gate": "SP"}],
                gate_scores=[{"gate": "SC1"}, {"gate": "SP"}],
            )

    def test_nothing_about_a_secret_gate_leaves_when_the_task_hides_secrets(self):
        data = self.block(False)
        self.assertEqual([a["gate"] for a in data["annotations"]], ["SP"])
        self.assertEqual([a["gate"] for a in data["score_log_entries"]], ["SP"])
        self.assertEqual([a["gate"] for a in data["gate_scores"]], ["SP"])
        self.assertEqual(list(data["gate_times"]), ["SP"])

    def test_everything_goes_when_the_task_shows_secrets(self):
        data = self.block(True)
        self.assertEqual(len(data["score_log_entries"]), 2)
        self.assertIn("SC1", data["gate_times"])


class TestWaypointCache(TestCase):
    def test_a_compiled_route_is_rehydrated_once_per_configuration_version(self):
        from display.services import gate_results

        gate_results._waypoint_cache.clear()
        c = MagicMock()
        config = c.contestanttaskconfiguration
        config.is_valid = True
        config.pk, config.updated_at = 5, "v1"
        config.compiled_effective_route_payload = {"effective_waypoints": [{"name": "SP"}]}
        with patch("display.services.gate_results.get_effective_route_waypoints", return_value=ROUTE) as rehydrate:
            gate_results.effective_waypoints_for(c)
            gate_results.effective_waypoints_for(c)
            self.assertEqual(rehydrate.call_count, 1)
            config.updated_at = "v2"
            gate_results.effective_waypoints_for(c)
            self.assertEqual(rehydrate.call_count, 2)


class TestNavigationTaskSaysWhetherHiddenGatesAreTimed(TestCase):
    def test_the_map_is_told_when_hidden_gate_times_never_score(self):
        from display.serialisers import NavigationTaskNestedTeamRouteSerialiser

        serialiser = NavigationTaskNestedTeamRouteSerialiser()
        for task_subtype, timed in (
            (CURVE_NAVIGATION_TIME_ESTIMATION, False),
            (PRECISION_NAVIGATION, True),
            (None, True),
        ):
            with self.subTest(task_subtype=task_subtype):
                task = SimpleNamespace(task_subtype=task_subtype)
                self.assertEqual(serialiser.get_hidden_gates_timed(task), timed)
