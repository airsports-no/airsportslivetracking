"""The synthetic flight tool (display.services.synthetic_flight_choices and the synthetic_flight command).

For every family of task types a contestant WITHOUT a declaration gets a flight, which is scored by the real calculators
(`run_flight`) and compared with what the rules of the task give for a perfect flight of what was chosen: the catalogue
oracle (catalogue_oracle.py) for the CIMA tasks, the rules of the task for the legacy ones. The tests that follow are
about the tool: the same seed, existing declarations, deviations, errors, the GPX file and the command.
"""

import datetime
import io
import math
import os
import tempfile

import gpxpy
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from display.calculators.tests import catalogue_oracle as oracle
from display.calculators.tests.cima_scenario_support import CimaScenarioCase
from display.calculators.tests.flight_simulator import (
    SimPosition,
    add_contestant,
    build_task,
    circle_flight,
    circle_route_geojson,
    contract_route_geojson,
    hunt_route_geojson,
    landing_area_feature,
    local_point,
    precision_route_geojson,
    run_flight,
    runway_gate_feature,
)
from display.models import Contestant, PlayingCard
from display.services.synthetic_flight import KNOT_IN_MS, LateralOffset, TimeOffset
from display.services.synthetic_flight_choices import (
    GENERATORS,
    SyntheticFlightError,
    generator_for,
    positions_to_gpx,
    synthetic_flight_for,
)
from display.utilities.task_types import (
    CIRCLE,
    CONTRACT_NAVIGATION_TIME_CONTROLS,
    DURATION,
    LANDING,
    LIMITED_FUEL_TURNPOINT_HUNT,
    POKER,
    TASK_TYPE_REGISTRY,
    TURNPOINT_HUNT,
    UNSPECIFIED_TASK_TYPE,
    TaskTypeDefinition,
)

START = (60.0, 11.0)
CONTRACT_CATALOGUE = {"A": (2500, -1500), "B": (6000, 1500), "C": (12500, -1500), "D": (15500, 1500)}
HUNT_COMPULSORY = {"CP1": (0, 0), "CP2": (6000, 0), "CP3": (12000, 0)}
HUNT_TARGETS = {"A": (3000, -1500, 100), "B": (9000, 1500, 100), "C": (4500, 2000, 50), "D": (10500, -2000, 50)}
SEQUENCE_BONUS = 250
CIRCLE_CENTRE = (59.895825678413914, 10.624465942382812)


def fresh(task):
    """The contestant as the database holds it (a declaration was saved by the tool)."""
    return Contestant.objects.get(pk=task.contestant.pk)


def fly(task, **options):
    """(the flight, the result of scoring it) for the task's contestant."""
    flight = synthetic_flight_for(task.contestant, **options)
    return flight, run_flight(fresh(task), flight.positions)


def build_contract(declaration=None):
    task = build_task(
        contract_route_geojson(catalogue=CONTRACT_CATALOGUE),
        task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS,
        scorecard_shortcut="CIMA Precision",
        whole_second_gate_times=True,
    )
    return task.declare(declaration) if declaration else task


def build_hunt(subtype, declaration=None):
    def configure(scorecard):
        scorecard.turnpoint_hunt_sequence_bonus = SEQUENCE_BONUS

    task = build_task(
        hunt_route_geojson(compulsory=HUNT_COMPULSORY, catalogue=HUNT_TARGETS),
        task_subtype=subtype,
        scorecard_shortcut="CIMA Precision",
        configure_scorecard=configure,
        whole_second_gate_times=True,
    )
    return task.declare(declaration) if declaration else task


def build_precision():
    return build_task(precision_route_geojson(), whole_second_gate_times=True)


class GateTimedFlightTest(TestCase):
    def test_a_perfect_flight_over_a_precision_route_has_no_penalty(self):
        """The rules of the legacy precision task: nothing is penalised when every gate is crossed on time."""
        task = build_precision()
        flight, result = fly(task, seed=1)
        self.assertEqual([m for m in result.messages if m.score], [])
        self.assertEqual(result.final_total, 0)
        self.assertEqual(sorted(result.gate_passing_times), ["FP", "SP", "TP1", "TP2"])
        self.assertTrue(all(result.gate_passing_times.values()))
        self.assertIsNone(flight.declaration_created)

    def test_a_late_gate_is_penalised_and_a_later_one_is_penalised_more(self):
        task = build_precision()
        penalties = [
            fly(task, seed=1, deviations=[TimeOffset("TP1", seconds)])[1].final_total for seconds in (0, 20, 60)
        ]
        self.assertEqual(penalties[0], 0)
        self.assertGreater(penalties[1], penalties[0])
        self.assertGreater(penalties[2], penalties[1])

    def test_a_gate_missed_costs_points(self):
        task = build_precision()
        result = fly(task, seed=1, deviations=[LateralOffset("TP2", 3000)])[1]
        self.assertIn("TP2", result.missed_gates)
        self.assertGreater(result.final_total, 0)

    def test_an_unknown_gate_is_an_error_that_lists_the_valid_ones(self):
        task = build_precision()
        with self.assertRaisesMessage(SyntheticFlightError, "'NOPE' is not a gate of this flight"):
            synthetic_flight_for(task.contestant, deviations=[TimeOffset("NOPE", 5)])
        try:
            synthetic_flight_for(task.contestant, deviations=[TimeOffset("NOPE", 5)])
        except SyntheticFlightError as error:
            self.assertIn("SP, TP1, TP2, FP", str(error))


class ContractFlightTest(CimaScenarioCase):
    def test_a_contestant_without_a_declaration_gets_one_and_flies_it_perfectly(self):
        task = build_contract()
        self.assertFalse(
            getattr(task.contestant, "contestanttaskconfiguration", None)
            and task.contestant.contestanttaskconfiguration.is_valid
        )
        flight, result = fly(task, seed=3)
        declared = flight.declaration_created
        self.assertIsNotNone(declared)
        sequence = declared["declared_sequence"]
        points = [name for name in sequence if name not in ("MP", "FP")]
        self.assertIn(len(points), (2, 3))
        self.assertTrue(set(points) <= set(CONTRACT_CATALOGUE))
        self.assertEqual(sequence[-1], "FP")
        self.assertEqual(sequence.count("MP"), 1)
        # The declaration is the saved one, valid, and the times follow T.
        contestant = fresh(task)
        self.assertTrue(contestant.contestanttaskconfiguration.is_valid)
        times = contestant.gate_times
        t = declared["declared_t_seconds"]
        self.assertEqual((times["MP"] - times["SP"]).total_seconds(), t)
        self.assertEqual((times["FP"] - times["MP"]).total_seconds(), t)
        # T is the longer half at the air speed, rounded up to the second.
        self.assertGreater(t * 75 * KNOT_IN_MS, 9000)
        # A perfect flight of the declared points: the catalogue's Q and the application's.
        reference = add_contestant(task, declaration_payload=contestant.contestanttaskconfiguration.declaration_payload)
        reference.run(reference.generate_track([]))
        expected = self.final_against_reference(
            oracle.q_contract_navigation(len(points), len(points), [0, 0, 0]),
            oracle.q_contract_navigation(len(points), len(points), [0, 0, 0]),
        )
        self.assertEqual(expected, 1000)
        self.assert_final_score(run_flight(contestant, flight.positions), expected, "synthetic contract flight")

    def test_the_declared_points_are_flown_in_the_declared_order(self):
        task = build_contract()
        flight, result = fly(task, seed=5)
        sequence = flight.declaration_created["declared_sequence"]
        flown = [
            name
            for name, _ in sorted(
                ((name, time) for name, time in result.gate_passing_times.items() if time), key=lambda item: item[1]
            )
        ]
        self.assertEqual(flown, ["SP", *sequence])

    def test_a_late_mp_costs_points(self):
        task = build_contract()
        reference_flight = synthetic_flight_for(task.contestant, seed=3)
        reference = add_contestant(
            task, declaration_payload=fresh(task).contestanttaskconfiguration.declaration_payload
        )
        reference.run(reference.generate_track([]))
        perfect = run_flight(fresh(task), reference_flight.positions).score
        late = run_flight(
            fresh(task), synthetic_flight_for(task.contestant, seed=3, deviations=[TimeOffset("MP", 20)]).positions
        ).score
        self.assertEqual(perfect, 1000)
        self.assertLess(late, perfect)

    def test_the_same_seed_gives_the_same_flight_and_declaration(self):
        first = synthetic_flight_for(build_contract().contestant, seed=11)
        second = synthetic_flight_for(build_contract().contestant, seed=11)
        self.assertEqual(first.declaration_created, second.declaration_created)
        self.assertEqual(
            [(p.latitude, p.longitude, p.altitude) for p in first.positions],
            [(p.latitude, p.longitude, p.altitude) for p in second.positions],
        )
        seeds = {
            tuple(synthetic_flight_for(build_contract().contestant, seed=seed).declaration_created["declared_sequence"])
            for seed in range(8)
        }
        self.assertGreater(len(seeds), 1)

    def test_an_existing_declaration_is_flown_and_not_replaced_unless_asked(self):
        declaration = {"declared_sequence": ["A", "B", "MP", "C", "D", "FP"], "declared_t_seconds": 240}
        task = build_contract(declaration)
        flight = synthetic_flight_for(task.contestant, seed=2)
        self.assertIsNone(flight.declaration_created)
        self.assertEqual(
            fresh(task).contestanttaskconfiguration.declaration_payload["declared_sequence"],
            declaration["declared_sequence"],
        )
        self.assertEqual(flight.choices["declared_sequence"], declaration["declared_sequence"])
        # perfect with the pilot's own declaration
        reference = add_contestant(task, declaration_payload=declaration)
        reference.run(reference.generate_track([]))
        self.assertEqual(run_flight(fresh(task), flight.positions).score, 1000)
        redeclared = synthetic_flight_for(task.contestant, seed=2, redeclare=True)
        self.assertIsNotNone(redeclared.declaration_created)
        stored = fresh(task).contestanttaskconfiguration.declaration_payload
        self.assertEqual(stored["declared_sequence"], redeclared.declaration_created["declared_sequence"])
        self.assertLess(len(stored["declared_sequence"]), 6)


    def stored_state(self, task):
        configuration = fresh(task).contestanttaskconfiguration
        return (
            configuration.pk,
            configuration.declaration_payload,
            configuration.compiled_effective_route_payload,
            {name: time.isoformat() for name, time in fresh(task).gate_times.items()},
        )

    def test_a_failed_flight_leaves_the_existing_declaration_and_compiled_task_as_they_were(self):
        declaration = {"declared_sequence": ["A", "B", "MP", "C", "D", "FP"], "declared_t_seconds": 240}
        task = build_contract(declaration)
        before = self.stored_state(task)
        for options in (
            {"deviations": [TimeOffset("TYPO", 5)]},  # an unknown gate, found after the declaration is saved
            {"deviations": [TimeOffset("MP", 100000)]},  # a deviation that does not fit
        ):
            with self.subTest(options=options):
                with self.assertRaises(SyntheticFlightError):
                    synthetic_flight_for(task.contestant, seed=2, redeclare=True, **options)
                self.assertEqual(self.stored_state(task), before)
        # a flight that is made keeps the new declaration, and flies the route compiled from it
        flight = synthetic_flight_for(task.contestant, seed=2, redeclare=True, deviations=[TimeOffset("MP", 5)])
        stored = self.stored_state(task)
        self.assertEqual(stored[1]["declared_sequence"], flight.declaration_created["declared_sequence"])
        self.assertNotEqual(stored[1], before[1])

    def test_a_failed_flight_with_no_declaration_leaves_none(self):
        task = build_contract()
        with self.assertRaises(SyntheticFlightError):
            synthetic_flight_for(task.contestant, seed=2, deviations=[TimeOffset("TYPO", 5)])
        configuration = getattr(fresh(task), "contestanttaskconfiguration", None)
        self.assertFalse(configuration and configuration.declaration_payload)

    def test_more_catalogue_points_than_the_search_can_order_are_refused_before_it_starts(self):
        catalogue = {f"P{number}": (1000 * number, (-1) ** number * 1000) for number in range(1, 10)}
        task = build_task(
            contract_route_geojson(catalogue=catalogue),
            task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS,
            scorecard_shortcut="CIMA Precision",
            whole_second_gate_times=True,
        )
        with self.assertRaisesMessage(SyntheticFlightError, "at most 6 catalogue points, 9 were asked for"):
            synthetic_flight_for(task.contestant, seed=1, include_points=list(catalogue))
        # six are searched exactly, at once
        flight = synthetic_flight_for(task.contestant, seed=1, include_points=list(catalogue)[:6])
        self.assertEqual(len(flight.declaration_created["declared_sequence"]) - 2, 6)


class HuntFlightTest(TestCase):
    def check(self, subtype, expect_sequence):
        task = build_hunt(subtype)
        flight, result = fly(task, seed=4)
        declared = flight.declaration_created
        self.assertIsNotNone(declared)
        self.assertEqual(sorted(declared["compulsory_point_times"]), ["CP1", "CP2", "CP3"])
        self.assertEqual("declared_sequence" in declared, expect_sequence)
        targets = flight.choices["free_targets"]
        self.assertIn(len(targets), (2, 3))
        values = [HUNT_TARGETS[name][2] for name in targets]
        if expect_sequence:
            sequence = declared["declared_sequence"]
            self.assertEqual(sorted(sequence), sorted([*HUNT_COMPULSORY, *targets]))
            # the targets lie between the first and the last compulsory point
            self.assertIn(sequence[0], HUNT_COMPULSORY)
            self.assertIn(sequence[-1], HUNT_COMPULSORY)
            expected = oracle.q_turnpoint_hunt(values, [0, 0, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True)
        else:
            expected = oracle.q_limited_fuel_turnpoint_hunt(values, [0, 0, 0])
        self.assertEqual(fresh(task).contestanttaskconfiguration.is_valid, True)
        self.assertEqual(result.raw_quality, expected)
        return task, flight, result

    def test_turnpoint_hunt_without_a_declaration(self):
        task, flight, result = self.check(TURNPOINT_HUNT, True)
        # the timed points are declared and flown at the declared times (1 s resolution)
        passing = result.gate_passing_times
        for name, value in flight.declaration_created["compulsory_point_times"].items():
            declared = datetime.datetime.fromisoformat(value)
            self.assertLessEqual(abs((passing[name] - declared).total_seconds()), 1)

    def test_limited_fuel_hunt_without_a_declaration(self):
        self.check(LIMITED_FUEL_TURNPOINT_HUNT, False)

    def test_times_follow_the_air_speed(self):
        task = build_hunt(TURNPOINT_HUNT)
        flight = synthetic_flight_for(task.contestant, seed=4)
        times = {
            n: datetime.datetime.fromisoformat(v)
            for n, v in flight.declaration_created["compulsory_point_times"].items()
        }
        ordered = sorted(times, key=times.get)
        # the three timed points are 6 km apart on a line: at 75 kt (38.6 m/s) that is 155 s, plus the targets' detour
        self.assertGreater((times[ordered[2]] - times[ordered[0]]).total_seconds(), 12000 / (75 * KNOT_IN_MS) - 1)

    def test_an_existing_declaration_is_flown_not_replaced(self):
        start = datetime.datetime(2020, 8, 1, 8, 15, tzinfo=datetime.timezone.utc)
        times = {
            name: (start + datetime.timedelta(seconds=offset)).isoformat()
            for name, offset in zip(HUNT_COMPULSORY, (0, 174, 348))
        }
        declaration = {"compulsory_point_times": times, "declared_sequence": ["CP1", "A", "CP2", "B", "CP3"]}
        task = build_hunt(TURNPOINT_HUNT, declaration)
        flight, result = fly(task, seed=9)
        self.assertIsNone(flight.declaration_created)
        self.assertEqual(flight.choices["flown_order"], ["CP1", "A", "CP2", "B", "CP3"])
        self.assertEqual(
            result.raw_quality,
            oracle.q_turnpoint_hunt([100, 100], [0, 0, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True),
        )
        redeclared = synthetic_flight_for(task.contestant, seed=9, redeclare=True)
        self.assertIsNotNone(redeclared.declaration_created)
        self.assertNotEqual(
            fresh(task).contestanttaskconfiguration.declaration_payload["compulsory_point_times"], times
        )

    def test_a_late_timed_point_costs_ten_points_per_second_beyond_the_tolerance(self):
        task = build_hunt(TURNPOINT_HUNT)
        flight = synthetic_flight_for(task.contestant, seed=4)
        middle = sorted(
            flight.declaration_created["compulsory_point_times"],
            key=flight.declaration_created["compulsory_point_times"].get,
        )[1]
        late = synthetic_flight_for(task.contestant, seed=4, deviations=[TimeOffset(middle, 25)])
        result = run_flight(fresh(task), late.positions)
        values = [HUNT_TARGETS[name][2] for name in flight.choices["free_targets"]]
        expected = oracle.q_turnpoint_hunt(values, [0, 25, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True)
        self.assertEqual(result.raw_quality, expected)


class HuntIncludeTest(TestCase):
    def test_an_unknown_point_asked_for_is_an_error_and_a_known_one_is_flown(self):
        task = build_hunt(TURNPOINT_HUNT)
        with self.assertRaisesMessage(SyntheticFlightError, "'TYPO' is not a catalogue point of this task"):
            synthetic_flight_for(task.contestant, seed=4, include_points=["TYPO"])
        flight = synthetic_flight_for(task.contestant, seed=4, include_points=["D"])
        self.assertIn("D", flight.choices["free_targets"])


class CircleFlightTest(CimaScenarioCase):
    def build(self, exit_m=(0.0, 600.0), **scorecard_values):
        def configure(scorecard):
            for key, value in scorecard_values.items():
                setattr(scorecard, key, value)

        return build_task(
            circle_route_geojson(CIRCLE_CENTRE, (-1000.0, 0.0), (150.0, 0.0), exit_m),
            task_subtype=CIRCLE,
            scorecard_shortcut="CIMA Precision",
            configure_scorecard=configure,
        )

    def test_the_default_circle_scores_the_maximum(self):
        task = self.build()
        flight, result = fly(task, seed=1)
        self.assertEqual(flight.choices["radius_m"], 500)
        self.assertEqual(flight.choices["direction"], "left")
        expected = oracle.circle_final_score(500.0, 500.0)
        self.assertEqual(expected, 250)
        self.assert_final_score(result, expected, "default circle")

    def test_a_smaller_circle_to_the_left_scores_the_maximum_and_a_radius_outside_the_limits_scores_nothing(self):
        task = self.build()
        _, result = fly(task, radius_m=300.0)
        # The catalogue's 250 needs Rmin = Rmax exactly; at one position a second the flown circle is a polygon and the
        # application interpolates the crossing of X between two samples, which is a fraction of a metre inside the
        # circle: 0.6 m of 300 m is one point.
        self.assertAlmostEqual(result.score, oracle.circle_final_score(300.0, 300.0), delta=1.0)
        _, result = fly(task, radius_m=900.0)
        self.assert_final_score(
            result, oracle.circle_final_score(900.0, 900.0), "900 m is outside the 200-750 m limits"
        )
        self.assertEqual(oracle.circle_final_score(900.0, 900.0), 0)

    def test_the_default_radius_is_kept_within_the_scorecard_limits(self):
        # the exit marker lies outside the circle, so that the circle does not cross the exit gate on its way round
        task = self.build(exit_m=(0.0, 1200.0), circle_radius_min_m=600.0, circle_radius_max_m=800.0)
        flight, result = fly(task, seed=1)
        self.assertEqual(flight.choices["radius_m"], 610)
        self.assertAlmostEqual(
            result.score, oracle.circle_final_score(610.0, 610.0, radius_limits=(600.0, 800.0)), delta=1.0
        )

    def test_a_clockwise_circle_is_penalised_by_the_catalogue(self):
        task = self.build()
        flight, result = fly(task, direction="right")
        self.assertTrue(flight.notes)
        self.assert_final_score(result, oracle.circle_final_score(500.0, 500.0, clockwise=True), "to the right")

    def entry_task(self, angle_deg, distance_m=150.0, exit_m=(0.0, 1200.0)):
        radians = math.radians(angle_deg)
        entry = (distance_m * math.cos(radians), distance_m * math.sin(radians))  # counter-clockwise from the run in
        return build_task(
            circle_route_geojson(CIRCLE_CENTRE, (-1000.0, 0.0), entry, exit_m),
            task_subtype=CIRCLE,
            scorecard_shortcut="CIMA Precision",
        )

    def test_the_default_circle_scores_the_maximum_for_an_entry_marker_at_any_bearing(self):
        # The scored arc starts at the first crossing of the entry line (the line through CM and X) after the first
        # 180 degrees, wherever X lies, and the sweep carries the aircraft 360 degrees on from there.
        refused = []
        for distance in (150.0, 400.0, 700.0):
            for angle in range(0, 360, 15):
                with self.subTest(entry_angle_deg=angle, entry_distance_m=distance):
                    task = self.entry_task(angle, distance)
                    try:
                        _, result = fly(task, seed=1)
                    except SyntheticFlightError as error:
                        # Only an entry gate crossed where the scoring disqualifies every flight is refused, with its reason
                        self.assertIn("not flown over SP and CM", str(error))
                        # and the scoring does disqualify the flight that was refused, so no good flight is lost
                        raw = circle_flight(
                            local_point(CIRCLE_CENTRE, -1000.0, 0.0),
                            CIRCLE_CENTRE,
                            local_point(CIRCLE_CENTRE, 0.0, -1200.0),
                            start_time=task.gate_times["SP"],
                            radius_m=500.0,
                        )
                        self.assertEqual(run_flight(fresh(task), raw).score, 0)
                        refused.append((distance, angle))
                        continue
                    self.assertAlmostEqual(result.score, oracle.circle_final_score(500.0, 500.0), delta=1.0)
        self.assertTrue(refused)  # the check is exercised

    def test_an_entry_gate_crossed_before_the_centre_on_the_run_in_is_refused_with_the_reason(self):
        # Every flight over SP and CM is disqualified by the scoring then (a perfect one too): say so instead
        for angle in (157, 170, 180, 200):
            with self.subTest(entry_angle_deg=angle):
                task = self.entry_task(angle)
                with self.assertRaisesMessage(SyntheticFlightError, "not flown over SP and CM"):
                    synthetic_flight_for(task.contestant, seed=1)

    def test_an_exit_gate_that_the_circle_crosses_is_refused_with_the_reason(self):
        # The scoring ends the circle at the exit gate: the scored 360 degrees would never be completed
        task = self.entry_task(0, exit_m=(0.0, 300.0))
        with self.assertRaisesMessage(SyntheticFlightError, "crosses the circle"):
            synthetic_flight_for(task.contestant, seed=1)

    def test_a_circle_of_a_radius_that_takes_longer_than_a_flight_may_is_refused_in_words(self):
        task = self.build()
        with self.assertRaisesMessage(SyntheticFlightError, "positions, more than the 25,000 that a flight may have"):
            synthetic_flight_for(task.contestant, radius_m=50_000_000.0)

    def test_deviations_are_refused(self):
        task = self.build()
        with self.assertRaisesMessage(SyntheticFlightError, "do not apply to the circle"):
            synthetic_flight_for(task.contestant, deviations=[TimeOffset("SP", 5)])


DURATION_START = START
LANDING_AREA = landing_area_feature(START, (17000, 19000), (-500, 500))


def build_duration(features=(LANDING_AREA,), **scorecard_values):
    def configure(scorecard):
        for key, value in scorecard_values.items():
            setattr(scorecard, key, value)

    return build_task(
        {"type": "FeatureCollection", "features": list(features)},
        task_subtype=DURATION,
        scorecard_shortcut="CIMA Duration",
        configure_scorecard=configure,
    )


class DurationFlightTest(CimaScenarioCase):
    def assert_duration(self, task, minutes, result):
        (message,) = result.messages_of_type("duration_airborne_time")
        airborne = (message.actual - message.planned).total_seconds()
        self.assertAlmostEqual(airborne, minutes * 60, delta=2)
        self.assertFalse(result.messages_of_type("duration_landing_area_outside"))
        expected = oracle.final_scores([oracle.q_duration(airborne)])
        self.assertEqual(expected, [1000])
        self.assertEqual(result.score, expected[0])

    def test_a_route_with_only_a_landing_area_default_ten_minutes(self):
        task = build_duration()
        flight, result = fly(task, seed=1)
        self.assertEqual(flight.choices["airborne_minutes"], 10)
        self.assert_duration(task, 10, result)

    def test_the_airborne_time_can_be_chosen_and_is_longer_than_the_straight_line(self):
        task = build_duration()
        flight, result = fly(task, airborne_minutes=30)
        self.assert_duration(task, 30, result)

    def test_the_default_follows_a_short_maximum_task_duration(self):
        task = build_duration(maximum_task_duration_minutes=6)
        flight = synthetic_flight_for(task.contestant)
        self.assertEqual(flight.choices["airborne_minutes"], 5)

    def test_a_route_with_takeoff_and_landing_gates(self):
        features = [
            runway_gate_feature("takeoff", START, 100.0),
            runway_gate_feature("landing", START, 17500.0, 1000.0),
            LANDING_AREA,
        ]
        task = build_duration(features)
        flight, result = fly(task, airborne_minutes=12)
        self.assertEqual(flight.choices["take_off"], "the take-off gate")
        self.assertEqual(flight.choices["landing"], "the landing gate")
        gate_messages = [m.message for m in result.messages_of_type("gate_score")]
        self.assertEqual(len(gate_messages), 2)
        self.assertTrue(gate_messages[0].startswith("passing takeoff gate"), gate_messages)
        self.assertTrue(gate_messages[1].startswith("passed landing gate"), gate_messages)
        self.assert_duration(task, 12, result)

    def test_a_route_with_a_landing_gate_only(self):
        features = [runway_gate_feature("landing", START, 17500.0, 1000.0), LANDING_AREA]
        task = build_duration(features)
        _, result = fly(task, airborne_minutes=8)
        self.assert_duration(task, 8, result)

    def test_a_route_with_nothing_to_fly_between_is_an_error(self):
        task = build_duration(())
        with self.assertRaisesMessage(SyntheticFlightError, "no take-off gate, landing gate or landing area"):
            synthetic_flight_for(task.contestant)

    def test_a_flight_of_more_positions_than_a_flight_may_have_is_refused_in_words(self):
        task = build_duration()
        with self.assertRaisesMessage(SyntheticFlightError, "positions, more than the 25,000 that a flight may have"):
            synthetic_flight_for(task.contestant, airborne_minutes=1000000)

    def test_an_airborne_time_of_zero_is_refused_and_not_taken_for_the_default(self):
        task = build_duration()
        for minutes in (0, 0.0, -3):
            with self.subTest(minutes=minutes):
                with self.assertRaisesMessage(SyntheticFlightError, "airborne time must be longer than zero"):
                    synthetic_flight_for(task.contestant, airborne_minutes=minutes)

    def test_deviations_are_refused(self):
        task = build_duration()
        with self.assertRaisesMessage(SyntheticFlightError, "do not apply to the duration task"):
            synthetic_flight_for(task.contestant, deviations=[TimeOffset("SP", 5)])


class ConcaveLandingAreaTest(SimpleTestCase):
    """A U: two arms and a gap between them, open to the north. The average of its corners lies in the gap."""

    U = [(0, 0), (3000, 0), (3000, 3000), (2000, 3000), (2000, 1000), (1000, 1000), (1000, 3000), (0, 3000)]
    U = [(float(x), float(y)) for x, y in U]

    def test_the_stop_is_inside_the_area_and_not_in_the_gap(self):
        from display.services.synthetic_flight_choices import _inside, _interior_point

        average = (sum(p[0] for p in self.U) / len(self.U), sum(p[1] for p in self.U) / len(self.U))
        self.assertFalse(_inside(average, self.U))  # the old stop
        self.assertTrue(_inside(_interior_point(self.U), self.U))
        rectangle = [(0.0, 0.0), (4000.0, 0.0), (4000.0, 1000.0), (0.0, 1000.0)]
        self.assertEqual(_interior_point(rectangle), (2000.0, 500.0))  # the middle, as before

    def test_the_stop_outside_the_area_is_outside_with_its_margin(self):
        from display.services.synthetic_flight_choices import _inside, _outside_the_area

        # A gap of 100 m between the arms: flying east from the left arm in steps of 250 m the first point outside is in
        # the gap and the margin of 150 m on takes it into the right arm, which is not outside
        narrow = [(0, 0), (3000, 0), (3000, 3000), (1100, 3000), (1100, 1000), (1000, 1000), (1000, 3000), (0, 3000)]
        narrow = [(float(x), float(y)) for x, y in narrow]
        stop = _outside_the_area((800.0, 2000.0), (1.0, 0.0), narrow)
        self.assertFalse(_inside(stop, narrow))
        self.assertGreater(stop[0], 3000.0)


class PokerFlightTest(TestCase):
    def test_every_gate_of_the_route_gives_a_card(self):
        """The rules of the poker run: a card for every gate the aircraft comes within the gate's radius of, once."""
        task = build_task(
            precision_route_geojson(), task_type=POKER, scorecard_shortcut="Pilot Poker Run", name="Poker task"
        )
        route_gates = [w.name for w in task.navigation_task.route.waypoints]
        self.assertEqual(route_gates, ["SP", "TP1", "TP2", "FP"])
        flight, _ = fly(task, seed=1)
        cards = PlayingCard.objects.filter(contestant=task.contestant)
        self.assertEqual(sorted(cards.values_list("waypoint_name", flat=True)), sorted(route_gates))
        self.assertEqual(flight.choices["gates_to_collect"], 4)
        self.assertEqual(len({card.card for card in cards}), 4)

    def straight_poker(self, leg_m=6000.0, legs=3):
        return build_task(
            precision_route_geojson(legs=((90.0, leg_m),) * legs),
            task_type=POKER,
            scorecard_shortcut="Pilot Poker Run",
            name="Poker task",
        )

    def test_a_skipped_gate_on_the_straight_line_between_the_others_is_flown_round_and_gives_no_card(self):
        task = self.straight_poker()
        flight, _ = fly(task, seed=1, skip_gates=["TP1"])
        cards = PlayingCard.objects.filter(contestant=task.contestant)
        self.assertEqual(sorted(cards.values_list("waypoint_name", flat=True)), ["FP", "SP", "TP2"])
        self.assertEqual(flight.choices["gates_skipped"], ["TP1"])
        # and round it by more than the radius (half the 1 NM gate line), both ways round and for several gates
        for skipped in (["TP2"], ["TP1", "TP2"]):
            with self.subTest(skipped=skipped):
                other = self.straight_poker()  # cards stay with the contestant that flew
                fly(other, seed=1, skip_gates=skipped)
                collected = PlayingCard.objects.filter(contestant=other.contestant).values_list(
                    "waypoint_name", flat=True
                )
                self.assertEqual(sorted(collected), sorted({"SP", "TP1", "TP2", "FP"} - set(skipped)))

    def test_a_flown_gate_between_the_radius_and_the_radius_and_the_spare_does_not_make_the_detour_impossible(self):
        from display.services.synthetic_flight_choices import POKER_CLEARANCE_M, _clear_of_gates, _nearest_on_segment

        radius = 926.0
        # The retained gate is 975 m from the skipped one: more than the radius, less than the radius and 100 m
        flown_at = (975.0, 0.0)
        path = [(5000.0, 0.0), flown_at, (-3000.0, 4000.0)]
        result = _clear_of_gates(path, [("TP1", (0.0, 0.0), radius)], [("SP", flown_at)])
        for a, b in zip(result, result[1:]):
            self.assertGreater(_nearest_on_segment((0.0, 0.0), a, b)[0], radius)
        self.assertIn(flown_at, result)
        # A gate further away than the spare allows keeps the whole spare
        far = _clear_of_gates(
            [(3000.0, 10.0), (-3000.0, 10.0)], [("TP1", (0.0, 0.0), radius)], [("SP", (3000.0, 10.0))]
        )
        nearest = min(_nearest_on_segment((0.0, 0.0), a, b)[0] for a, b in zip(far, far[1:]))
        self.assertGreaterEqual(nearest, radius + POKER_CLEARANCE_M - 1e-6)
        # and a retained gate inside the radius is still refused
        with self.assertRaisesMessage(SyntheticFlightError, "TP1 cannot be skipped"):
            _clear_of_gates(path, [("TP1", (0.0, 0.0), radius)], [("SP", (900.0, 0.0))])

    def test_the_single_gate_that_remains_is_flown_in_a_direction_that_clears_the_skipped_gate(self):
        from display.services.synthetic_flight_choices import _clear_of_gates, _nearest_on_segment, _single_gate_path

        radius = 926.0
        gate = (1500.0, 0.0)  # the skipped gate is 1500 m west of it: the old east-west path passed through its middle
        left_out = [((0.0, 0.0), radius)]
        path = _single_gate_path(gate, left_out)
        self.assertIn(gate, path)
        self.assertEqual(len(path), 3)
        result = _clear_of_gates(path, [("TP1", (0.0, 0.0), radius)], [("SP", gate)])
        for a, b in zip(result, result[1:]):
            self.assertGreater(_nearest_on_segment((0.0, 0.0), a, b)[0], radius)
        # nothing in the way: as before, east-west
        self.assertEqual(_single_gate_path(gate, []), [(0.0, 0.0), gate, (3000.0, 0.0)])

    def test_a_retained_gate_that_leaves_room_for_the_whole_spare_does_not_halve_it(self):
        from display.services.synthetic_flight_choices import POKER_CLEARANCE_M, _gate_clearances

        radius = 926.0
        # 1050 m from the middle: 124 m of room, more than the 100 m of spare
        self.assertEqual(
            _gate_clearances([("TP1", (0.0, 0.0), radius)], [("SP", (1050.0, 0.0))]),
            {"TP1": radius + POKER_CLEARANCE_M},
        )
        # less room than the spare: half of what is left; and on the radius is refused
        self.assertEqual(_gate_clearances([("TP1", (0.0, 0.0), radius)], [("SP", (976.0, 0.0))]), {"TP1": radius + 25.0})
        with self.assertRaisesMessage(SyntheticFlightError, "TP1 cannot be skipped"):
            _gate_clearances([("TP1", (0.0, 0.0), radius)], [("SP", (926.0, 0.0))])

    def test_the_single_gate_is_flown_along_a_heading_between_two_skipped_gates_that_none_of_the_eight_clears(self):
        from display.services.synthetic_flight_choices import POKER_CLEARANCE_M, _nearest_on_segment, _single_gate_path

        radius = 950.0
        left_out = [
            ((1500.0 * math.cos(math.radians(degrees)), 1500.0 * math.sin(math.radians(degrees))), radius)
            for degrees in (33.75, 123.75)
        ]
        path = _single_gate_path((0.0, 0.0), left_out)
        self.assertEqual(path[1], (0.0, 0.0))
        for centre, _ in left_out:
            nearest = min(_nearest_on_segment(centre, a, b)[0] for a, b in zip(path, path[1:]))
            self.assertGreaterEqual(nearest, radius + POKER_CLEARANCE_M)

    def test_the_lead_in_before_the_first_of_several_gates_clears_a_gate_that_is_skipped(self):
        from display.services.synthetic_flight_choices import POKER_CLEARANCE_M, _distance, _lead_in

        first, second = (0.0, 0.0), (3000.0, 0.0)
        # the skipped gate is where the lead-in would end (1000 m west of the first gate)
        keep = [((-1000.0, 0.0), 926.0 + POKER_CLEARANCE_M)]
        point = _lead_in(first, second, keep)
        self.assertAlmostEqual(_distance(point, first), 1000.0)
        self.assertGreaterEqual(_distance(point, keep[0][0]), keep[0][1])
        # nothing in the way: straight back along the first leg, as before
        self.assertEqual(_lead_in(first, second, []), (-1000.0, 0.0))
        task = self.straight_poker(leg_m=6000.0, legs=3)
        flight, _ = fly(task, seed=1, skip_gates=["TP2"])
        self.assertGreater(len(flight.positions), 0)

    def test_a_gate_within_the_radius_of_a_gate_that_is_flown_through_cannot_be_skipped(self):
        task = self.straight_poker(leg_m=500.0)  # the gates are 500 m apart, the radius is 926 m
        with self.assertRaisesMessage(SyntheticFlightError, "TP1 cannot be skipped"):
            synthetic_flight_for(task.contestant, seed=1, skip_gates=["TP1"])

    def test_deviations_are_refused(self):
        task = build_task(
            precision_route_geojson(), task_type=POKER, scorecard_shortcut="Pilot Poker Run", name="Poker task"
        )
        with self.assertRaisesMessage(SyntheticFlightError, "do not apply to the poker run"):
            synthetic_flight_for(task.contestant, deviations=[TimeOffset("SP", 5)])


class LandingFlightTest(TestCase):
    def build(self):
        return build_task(
            {"type": "FeatureCollection", "features": [runway_gate_feature("landing", START, 2000.0, 150.0, "LDG")]},
            task_type=LANDING,
            scorecard_shortcut="Landing",
            name="Landing task",
        )

    def test_each_approach_crosses_the_landing_gate_once(self):
        """The landing task counts a score entry for every crossing of the landing gate, 30 s or more apart."""
        for rounds in (1, 3):
            task = self.build()
            flight, result = fly(task, rounds=rounds)
            self.assertEqual(len(result.messages_of_type("landing_line")), rounds)
            self.assertEqual(flight.choices["expected_crossings"], rounds)

    def test_an_absurd_number_of_approaches_is_refused(self):
        task = self.build()
        with self.assertRaisesMessage(SyntheticFlightError, "at most 50 approaches, 1000000000 were asked for"):
            synthetic_flight_for(task.contestant, rounds=10**9)


class RegistryTest(SimpleTestCase):
    def test_every_task_type_of_the_registry_has_a_generator(self):
        for definition in (*TASK_TYPE_REGISTRY.values(), UNSPECIFIED_TASK_TYPE):
            with self.subTest(task_type=definition.key or "unspecified"):
                self.assertTrue(callable(generator_for(definition)))

    def test_a_task_type_without_a_generator_is_an_error(self):
        unknown = TaskTypeDefinition(
            key="made_up",
            rule_set=UNSPECIFIED_TASK_TYPE.rule_set,
            title="Made up",
            coarse_family="",
            calculator_pipeline=(),
        )
        with self.assertRaisesMessage(SyntheticFlightError, "made_up"):
            generator_for(unknown)

    def test_no_generator_is_left_over_for_a_task_type_that_does_not_exist(self):
        self.assertEqual(set(GENERATORS) - {definition.key for definition in TASK_TYPE_REGISTRY.values()}, {""})


class GpxTest(SimpleTestCase):
    def positions(self):
        start = datetime.datetime(2020, 8, 1, 8, 5, 0, 500000, tzinfo=datetime.timezone.utc)
        return [
            SimPosition(
                60.0 + 0.00001234567 * i,
                11.0 + 0.0000234567 * i,
                start + datetime.timedelta(seconds=i),
                1000.0 + i,
                75.0,
                90.0,
            )
            for i in range(20)
        ]

    def test_the_upload_reads_back_the_same_positions_and_times(self):
        from playback_tools.playback import validate_gpx_file

        positions = self.positions()
        text = positions_to_gpx(positions)
        validate_gpx_file(text)  # the check the upload makes
        gpx = gpxpy.parse(text.encode("utf-8"))  # what insert_gpx_file does
        points = [point for track in gpx.tracks for segment in track.segments for point in segment.points]
        self.assertEqual(len(points), len(positions))
        for point, position in zip(points, positions):
            self.assertAlmostEqual(point.latitude, position.latitude, places=7)
            self.assertAlmostEqual(point.longitude, position.longitude, places=7)
            self.assertAlmostEqual(point.elevation, position.altitude, places=2)
            self.assertLess(abs((point.time - position.time).total_seconds()), 0.001)
            self.assertIsNotNone(point.time.tzinfo)


def run_command(*args):
    out = io.StringIO()
    call_command("synthetic_flight", *args, stdout=out)
    return out.getvalue()


class CommandTest(TestCase):
    def run_command(self, *args):
        return run_command(*args)

    def test_a_gate_timed_contestant(self):
        task = build_precision()
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "flight.gpx")
            output = self.run_command(str(task.contestant.pk), "--output", path, "--seed", "3", "--late", "TP1=30")
            with open(path) as written:
                gpx = gpxpy.parse(written.read())
            self.assertGreater(len(gpx.tracks[0].segments[0].points), 100)
        self.assertIn("Seed: 3", output)
        self.assertIn("Gates: ['SP', 'TP1', 'TP2', 'FP']", output)
        self.assertIn("Declaration: none created", output)

    def test_the_default_file_name_is_in_the_current_directory(self):
        task = build_precision()
        with tempfile.TemporaryDirectory() as directory:
            before = os.getcwd()
            os.chdir(directory)
            try:
                self.run_command(str(task.contestant.pk))
                self.assertTrue(os.path.exists(f"synthetic_{task.contestant.pk}.gpx"))
            finally:
                os.chdir(before)

    def test_a_hunt_contestant_says_what_it_declared(self):
        task = build_hunt(TURNPOINT_HUNT)
        with tempfile.TemporaryDirectory() as directory:
            output = self.run_command(
                str(task.contestant.pk), "--output", os.path.join(directory, "f.gpx"), "--seed", "4"
            )
        self.assertIn("Declaration: created and saved", output)
        self.assertIn("Free targets:", output)
        self.assertIn("Declared sequence:", output)
        self.assertIn("Declared times:", output)

    def test_an_unknown_gate_is_a_clear_error(self):
        task = build_precision()
        with self.assertRaisesMessage(
            CommandError, "'XX' is not a gate of this flight. The gates that can be used are: SP, TP1, TP2, FP"
        ):
            self.run_command(str(task.contestant.pk), "--miss", "XX")

    def test_bad_arguments(self):
        task = build_precision()
        with self.assertRaisesMessage(CommandError, "--late needs GATE=NUMBER"):
            self.run_command(str(task.contestant.pk), "--late", "TP1")
        for value in ("TP1=nan", "TP1=inf", "TP1=-inf"):
            with self.assertRaisesMessage(CommandError, "needs a finite number"):
                self.run_command(str(task.contestant.pk), "--late", value)
        with self.assertRaisesMessage(CommandError, "--offset needs a finite number"):
            self.run_command(str(task.contestant.pk), "--offset", "TP1=nan")
        self.run_command(str(task.contestant.pk), "--late", "TP1=-5", "--output", os.devnull)  # early is fine
        with self.assertRaisesMessage(CommandError, "There is no contestant"):
            self.run_command("999999")


class CommandAtomicTest(TestCase):
    def test_a_failed_redeclaration_keeps_the_declaration_and_writes_no_file(self):
        declaration = {"declared_sequence": ["A", "B", "MP", "C", "D", "FP"], "declared_t_seconds": 240}
        task = build_contract(declaration)
        before = fresh(task).contestanttaskconfiguration.declaration_payload
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "flight.gpx")
            with self.assertRaisesMessage(CommandError, "'TYPO' is not a gate of this flight"):
                run_command(str(task.contestant.pk), "--redeclare", "--seed", "2", "--late", "TYPO=5", "--output", path)
            self.assertFalse(os.path.exists(path))
            self.assertEqual(fresh(task).contestanttaskconfiguration.declaration_payload, before)
            # without the mistake the new declaration is made and kept
            run_command(str(task.contestant.pk), "--redeclare", "--seed", "2", "--late", "MP=5", "--output", path)
            self.assertTrue(os.path.exists(path))
        self.assertNotEqual(fresh(task).contestanttaskconfiguration.declaration_payload, before)


class CommandScoreTest(TransactionTestCase):
    """--score runs the contestant processor, whose threads need committed data: a TransactionTestCase."""

    def test_score_replaces_the_track_and_asks_first(self):
        from unittest.mock import patch

        from display.models import ContestantTrack
        from utilities.mock_utilities import TraccarMock

        task = build_precision()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("display.calculators.contestant_processor.get_traccar_instance", return_value=TraccarMock),
            patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock),
            patch("display.signals.get_traccar_instance", return_value=TraccarMock),
        ):
            path = os.path.join(directory, "f.gpx")
            output = run_command(str(task.contestant.pk), "--output", path, "--seed", "3", "--score")
            self.assertIn("Scored: the contestant's score is now 0.0", output)
            self.assertTrue(task.contestant.contestantreceivedposition_set.exists())
            with patch("builtins.input", return_value="n"):
                with self.assertRaisesMessage(CommandError, "Not scored"):
                    run_command(str(task.contestant.pk), "--output", path, "--score")
            with patch("builtins.input", side_effect=EOFError):  # a closed stdin is a no, not a traceback
                with self.assertRaisesMessage(CommandError, "Not scored"):
                    run_command(str(task.contestant.pk), "--output", path, "--score")
            output = run_command(
                str(task.contestant.pk), "--output", path, "--seed", "3", "--score", "--yes", "--late", "TP1=40"
            )
            self.assertNotIn("score is now 0.0", output)
            self.assertGreater(ContestantTrack.objects.get(contestant=task.contestant).score, 0)


class ScoreFlightChecksBeforeTheResetTest(TestCase):
    def test_a_file_that_cannot_be_read_or_has_no_timed_position_is_refused_before_the_track_is_reset(self):
        from unittest.mock import patch

        from display.services import synthetic_flight_choices
        from display.services.synthetic_flight_choices import score_flight

        task = build_precision()
        flight, _ = fly(task, seed=1)
        for bad, message in (("not a gpx file", "could not be read"), (None, "no position with a time")):
            with self.subTest(bad=bad):
                with patch.object(Contestant, "reset_track_and_score") as reset, patch(
                    "playback_tools.playback.validate_gpx_file"
                ), patch.object(
                    synthetic_flight_choices,
                    "positions_to_gpx",
                    return_value=bad
                    or '<gpx version="1.1" creator="x"><trk><trkseg><trkpt lat="1" lon="1"></trkpt></trkseg></trk></gpx>',
                ):
                    with self.assertRaisesMessage(SyntheticFlightError, message):
                        score_flight(task.contestant, flight.positions)
                reset.assert_not_called()


class ScoreFlightEmptyTest(TestCase):
    def test_a_flight_without_positions_is_refused_before_the_track_is_reset(self):
        from unittest.mock import patch

        from display.services.synthetic_flight_choices import score_flight

        task = build_precision()
        with patch.object(Contestant, "reset_track_and_score") as reset:
            with self.assertRaisesMessage(SyntheticFlightError, "no positions to score"):
                score_flight(task.contestant, [])
        reset.assert_not_called()


class TraccarDownCommandTest(TestCase):
    """--score through a Traccar that refuses the login or cannot be reached is a CommandError, not a traceback."""

    def test_a_refused_login_and_an_unreachable_server_are_command_errors(self):
        import requests
        from unittest.mock import patch

        task = build_precision()
        for error, expected in (
            (Exception("Failed authenticating session: Invalid credentials"), "refused the login"),
            (requests.ConnectionError("no route"), "could not be reached"),
        ):
            # The directory owns the file: it is removed with it even when the command writes it before it fails
            with tempfile.TemporaryDirectory() as directory:
                with patch("playback_tools.playback.insert_gpx_file", side_effect=error):
                    with self.assertRaises(CommandError) as raised:
                        run_command(
                            str(task.contestant.pk), "--score", "--yes", "--output", os.path.join(directory, "f.gpx")
                        )
            self.assertIn(expected, str(raised.exception))
