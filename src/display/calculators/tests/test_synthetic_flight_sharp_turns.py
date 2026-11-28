"""A synthetic flight over a point where the route turns sharply.

Gate lines are perpendicular to the inbound leg, so a track that turns by more than 90 degrees exactly on the point
touches the gate line and goes back without crossing it. The chooser (synthetic_flight_for) therefore flies straight
on past such a point for a moment before it turns. The scores expected here are those of a perfect flight: the
catalogue oracle (catalogue_oracle.py) for the CIMA tasks, no penalty at all for a precision route.
"""

import datetime
import math

from django.test import SimpleTestCase

from display.calculators.tests import catalogue_oracle as oracle
from display.calculators.tests.cima_scenario_support import CimaScenarioCase
from display.calculators.tests.flight_simulator import (
    build_task,
    contract_route_geojson,
    hunt_route_geojson,
    local_point,
    precision_route_geojson,
    run_flight,
    waypoint,
)
from display.models import Contestant
from display.services.synthetic_flight import (
    DoubleCrossing,
    ProcedureTurn,
    VisitOrder,
    WrongDirectionCrossing,
    apply_deviations,
    build_plan,
    generate_track,
)
from display.services.synthetic_flight_choices import synthetic_flight_for
from display.utilities.coordinate_utilities import Projector
from display.utilities.task_types import CONTRACT_NAVIGATION_TIME_CONTROLS, TURNPOINT_HUNT

HUNT_COMPULSORY = {"CP1": (0, 0), "CP2": (6000, 0), "CP3": (12000, 0)}
SEQUENCE_BONUS = 250
SPEED_MS = 75 * 1852 / 3600


def fresh(task):
    return Contestant.objects.get(pk=task.contestant.pk)


class SharpTurnHuntTest(CimaScenarioCase):
    """A target flown to and from at an angle of 102, 136 and 160 degrees (the turn is the change of course)."""

    def check(self, target):
        along, across = target
        task = build_task(
            hunt_route_geojson(compulsory=HUNT_COMPULSORY, catalogue={"X": (along, across, 100)}),
            task_subtype=TURNPOINT_HUNT,
            scorecard_shortcut="CIMA Precision",
            configure_scorecard=lambda scorecard: setattr(scorecard, "turnpoint_hunt_sequence_bonus", SEQUENCE_BONUS),
            whole_second_gate_times=True,
        )
        start = datetime.datetime(2020, 8, 1, 8, 15, tzinfo=datetime.timezone.utc)
        to_x = (along**2 + across**2) ** 0.5
        x_to_cp2 = ((6000 - along) ** 2 + across**2) ** 0.5
        cp2 = round((to_x + x_to_cp2) / SPEED_MS)
        declaration = {
            "compulsory_point_times": {
                name: (start + datetime.timedelta(seconds=seconds)).isoformat()
                for name, seconds in (("CP1", 0), ("CP2", cp2), ("CP3", cp2 + round(6000 / SPEED_MS)))
            },
            "declared_sequence": ["CP1", "X", "CP2", "CP3"],
        }
        task = task.declare(declaration)
        flight = synthetic_flight_for(task.contestant, seed=1)
        self.assertEqual(flight.choices["flown_order"], ["CP1", "X", "CP2", "CP3"])
        result = run_flight(fresh(task), flight.positions)
        self.assertEqual(result.missed_gates, [])
        expected = oracle.q_turnpoint_hunt([100], [0, 0, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True)
        self.assertEqual(result.raw_quality, expected)

    def test_a_turn_of_102_degrees_at_a_target(self):
        self.check((1000, 3000))

    def test_a_turn_of_136_degrees_at_a_target(self):
        self.check((7000, 1500))

    def test_a_turn_of_160_degrees_at_a_target(self):
        self.check((8000, 1000))


class SharpTurnContractTest(CimaScenarioCase):
    CATALOGUE = {"E": (9000, -3000), "A": (11000, 500)}

    def check(self, point, expected_turn_over):
        task = build_task(
            contract_route_geojson(catalogue=self.CATALOGUE),
            task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS,
            scorecard_shortcut="CIMA Precision",
            whole_second_gate_times=True,
        )
        task = task.declare({"declared_sequence": [point, "MP", "FP"], "declared_t_seconds": 400})
        flight = synthetic_flight_for(task.contestant, seed=1)
        self.assertEqual(flight.choices["declared_sequence"], [point, "MP", "FP"])
        result = run_flight(fresh(task), flight.positions)
        self.assertEqual(result.missed_gates, [])
        expected = oracle.q_contract_navigation(1, 1, [0, 0, 0])
        self.assertEqual(result.raw_quality, expected)

    def test_a_turn_of_more_than_90_degrees_at_a_declared_point(self):
        self.check("E", 90)

    def test_a_turn_of_more_than_135_degrees_at_a_declared_point(self):
        self.check("A", 135)


class SharpTurnPrecisionTest(CimaScenarioCase):
    def test_a_turn_of_120_degrees_between_timed_gates_has_no_penalty(self):
        task = build_task(
            precision_route_geojson(legs=((90.0, 6000.0), (210.0, 5000.0), (90.0, 6000.0))),
            whole_second_gate_times=True,
        )
        flight = synthetic_flight_for(task.contestant, seed=1)
        result = run_flight(fresh(task), flight.positions)
        self.assertEqual(result.missed_gates, [])
        self.assertEqual([m for m in result.messages if m.score], [])
        self.assertEqual(result.final_total, 0)


class PlanTest(CimaScenarioCase):
    def test_the_overflight_keeps_every_gate_time_and_is_needed(self):
        task = build_task(
            precision_route_geojson(legs=((90.0, 6000.0), (210.0, 5000.0), (90.0, 6000.0))),
            whole_second_gate_times=True,
        )
        waypoints, times = task.effective_waypoints, task.gate_times
        plain = generate_track(waypoints, times, projector=task.projector)
        overflown = generate_track(waypoints, times, projector=task.projector, overfly_turns_deg=60.0)
        self.assertEqual([p.time for p in plain], [p.time for p in overflown])
        # Turning exactly on a point touches its gate line without crossing it: the artefact the overflight removes.
        self.assertTrue(run_flight(fresh(task), plain).missed_gates)
        crossings = task.crossings(overflown)
        for name in ("SP", "TP1", "TP2", "FP"):
            self.assertEqual(len(crossings[name]), 1, name)
            self.assertLess(abs(crossings[name][0].error_s), 1.0, name)


class ManoeuvresAtSharpTurnsTest(SimpleTestCase):
    """The point flown on past a sharp turn is made for the plain flight. A deviation that changes how a gate is left or
    where it comes in the order must not keep it as it was: the flight is made again from the legs that are flown."""

    ORIGIN = (60.0, 11.0)
    # name -> (metres east, metres south, seconds): 121 degrees to the left at TP1 and to the right at TP2
    ROUTE = {"SP": (0, 0, 0), "TP1": (6000, 0, 300), "TP2": (3000, -5000, 592), "FP": (8000, -5000, 842)}
    START = datetime.datetime(2020, 8, 1, 8, 11, tzinfo=datetime.timezone.utc)

    def setUp(self):
        self.waypoints = [
            waypoint(name, *local_point(self.ORIGIN, east, south)) for name, (east, south, _) in self.ROUTE.items()
        ]
        self.gate_times = {
            name: self.START + datetime.timedelta(seconds=seconds) for name, (_, _, seconds) in self.ROUTE.items()
        }
        self.projector = Projector(*self.ORIGIN)

    def plan(self, *deviations):
        plan = build_plan(self.waypoints, self.gate_times, self.projector, overfly_turns_deg=60.0)
        apply_deviations(plan, deviations)
        plan.validate()
        return plan

    @staticmethod
    def unit(a, b):
        length = math.hypot(b.x - a.x, b.y - a.y)
        return (b.x - a.x) / length, (b.y - a.y) / length

    def assert_flown_on_past_the_way_in(self, plan):
        """Every point flown on past a gate goes on in the direction of the last leg before it (the gate itself, or the
        second crossing of it)."""
        found = 0
        for index, knot in enumerate(plan.knots):
            if knot.overfly_of is None:
                continue
            found += 1
            plan.index_of(knot.overfly_of)  # of a gate that is in the plan
            previous = plan.knots[index - 1]
            incoming, outgoing = self.unit(plan.knots[index - 2], previous), self.unit(previous, knot)
            self.assertAlmostEqual(incoming[0] * outgoing[0] + incoming[1] * outgoing[1], 1.0, places=3)
        return found

    def test_the_plain_flight_goes_on_past_both_sharp_turns(self):
        plan = self.plan()
        self.assertEqual(self.assert_flown_on_past_the_way_in(plan), 2)

    def test_a_double_crossing_at_a_sharp_turn_is_made_and_goes_on_past_the_gate_after_the_second_crossing(self):
        plan = self.plan(DoubleCrossing("TP1", gap_s=60.0))
        index = plan.index_of("TP1")
        crossing, after = plan.knots[index + 5], plan.knots[index + 6]
        self.assertEqual(crossing.t, plan.knots[index].t + 60.0)
        self.assertEqual((crossing.x, crossing.y), (plan.knots[index].x, plan.knots[index].y))
        self.assertEqual(after.overfly_of, "TP1")
        self.assertGreater(after.t, crossing.t)
        self.assertEqual(self.assert_flown_on_past_the_way_in(plan), 1 + 1)  # TP1 (after the loop) and TP2 (untouched)
        self.assertEqual([knot.t for knot in plan.knots], sorted({knot.t for knot in plan.knots}))
        self.assertEqual(plan.knots[plan.index_of("TP2")].t, 592.0)

    def test_a_procedure_turn_at_a_sharp_turn_goes_on_to_the_next_gate(self):
        plan = self.plan(ProcedureTurn("TP1"))
        self.assertEqual(plan.overfly_knots("TP1"), [])  # the turn carries on past the gate by itself
        self.assertEqual(plan.knots[plan.index_of("TP2")].t, 592.0)
        self.assertEqual(self.assert_flown_on_past_the_way_in(plan), 1)  # TP2's

    def test_a_crossing_in_the_wrong_direction_at_a_sharp_turn_leads_on_to_the_next_gate(self):
        plan = self.plan(WrongDirectionCrossing("TP1"))
        self.assertEqual(plan.overfly_knots("TP1"), [])
        speeds = [plan.segment_speed(index) for index in range(len(plan.knots) - 1)]
        self.assertLess(max(speeds), 100.0)  # the path round the end of the line is not made in the 2 s of the overflight

    def test_the_points_flown_on_past_sharp_turns_follow_a_changed_visit_order(self):
        base = self.plan()
        plan = self.plan(VisitOrder(["TP2", "TP1"]))
        self.assertEqual([k.name for k in plan.knots if k.name], ["SP", "TP2", "TP1", "FP"])
        self.assertEqual(self.assert_flown_on_past_the_way_in(plan), 2)
        self.assertEqual(plan.knots[plan.index_of("TP2")].t, base.knots[base.index_of("TP1")].t)
        self.assertEqual(plan.knots[plan.index_of("TP2")].scheduled_t, base.knots[base.index_of("TP1")].t)

    def test_a_visit_order_leaves_a_flight_without_overflights_alone(self):
        plan = build_plan(self.waypoints, self.gate_times, self.projector)
        VisitOrder(["TP2", "TP1"]).apply(plan)
        self.assertEqual(self.assert_flown_on_past_the_way_in(plan), 0)
