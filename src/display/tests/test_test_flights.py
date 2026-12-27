"""Test flights of a navigation task (display.services.test_flights): the service, the capacity rules and the REST action.

The flights are scored by the real calculators: the track is queued as import_gpx_track (the task of an uploaded GPX file),
which these tests run in this process instead of on a Celery worker. The scores expected are those of the rules of the
tasks (the catalogue oracle for the CIMA tasks), not what the application happened to give.
"""

import datetime
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework.test import APITestCase

from display.calculators.tests import catalogue_oracle as oracle
from display.calculators.tests.flight_simulator import (
    build_task,
    circle_route_geojson,
    precision_route_geojson,
)
from display.calculators.tests.test_synthetic_flight_tool import (
    CIRCLE_CENTRE,
    HUNT_TARGETS,
    SEQUENCE_BONUS,
    build_contract,
    build_duration,
    build_hunt,
    build_precision,
)
from display.models import (
    Aeroplane,
    Contest,
    ContestSummary,
    ContestTeam,
    Contestant,
    ContestantTrack,
    ContestUsageLedger,
    Crew,
    MyUser,
    Person,
    PlayingCard,
    ScoreLogEntry,
    TaskSummary,
    Team,
    TeamTestScore,
)
from display.services import test_flights
from display.services.access_resolver import resolve_contest_access
from display.services.capacity_enforcement import _assert_can_reserve_task_slot, assert_can_start_contestant
from display.tasks import import_gpx_track
from display.utilities.task_types import (
    CIRCLE,
    POKER,
    TASK_TYPE_REGISTRY,
    TURNPOINT_HUNT,
    UNSPECIFIED_TASK_TYPE,
)
from utilities.mock_utilities import TraccarMock

# In the past, like the flights of the scoring tests
START = datetime.datetime(2020, 8, 1, 8, 11, tzinfo=datetime.timezone.utc)
TRACCAR_TARGETS = (
    "display.models.contestant.get_traccar_instance",
    "display.signals.get_traccar_instance",
    "display.calculators.contestant_processor.get_traccar_instance",
    "display.services.test_flights.get_traccar_instance",
)


def pilots_of_test_flights(contest):
    """The test pilots of one contest (the e-mail names the contest)."""
    return Person.objects.filter(email__endswith=f"-{contest.pk}@test-flight.invalid")


def planes_of_test_flights(contest):
    return Aeroplane.objects.filter(registration__startswith=f"TEST-{contest.pk}-")


def contestants_of_test_flights(task):
    return Contestant.objects.filter(navigation_task=getattr(task, "navigation_task", task), is_test_flight=True)


class TraccarMocked:
    """The Traccar server is replaced for every test."""

    def setUp(self):
        super().setUp()
        for target in TRACCAR_TARGETS:
            patcher = patch(target, return_value=TraccarMock)
            patcher.start()
            self.addCleanup(patcher.stop)


class Scoring(TraccarMocked):
    """The queued tracks are scored in this process, as the Celery task would."""

    def setUp(self):
        super().setUp()
        patcher = patch.object(import_gpx_track, "apply_async", side_effect=lambda args, **kw: import_gpx_track(*args))
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, task, **arguments):
        arguments.setdefault("start_time", START)
        arguments.setdefault("seed", 3)
        return test_flights.create_test_flights(task.navigation_task, **arguments)

    @staticmethod
    def track(created, kind):
        (flight,) = [item for item in created["flights"] if item["kind"] == kind]
        return ContestantTrack.objects.get(contestant_id=flight["contestant_id"])


class Queued(TraccarMocked):
    """The queued tracks are only collected: nothing is scored."""

    def setUp(self):
        super().setUp()
        self.queue = MagicMock()
        patcher = patch.object(import_gpx_track, "apply_async", self.queue)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, task, **arguments):
        arguments.setdefault("start_time", START)
        arguments.setdefault("seed", 3)
        return test_flights.create_test_flights(task.navigation_task, **arguments)


def build_poker():
    return build_task(
        precision_route_geojson(), task_type=POKER, scorecard_shortcut="Pilot Poker Run", name="Poker task"
    )


def build_circle():
    return build_task(
        circle_route_geojson(CIRCLE_CENTRE, (-1000.0, 0.0), (150.0, 0.0), (0.0, 600.0)),
        task_subtype=CIRCLE,
        scorecard_shortcut="CIMA Precision",
    )


# ---------------------------------------------------------------------------------------------------------------------
# What each family of task makes with errors, and scores
# ---------------------------------------------------------------------------------------------------------------------


class GateTimedTest(Scoring, TransactionTestCase):
    def test_a_perfect_flight_has_no_penalty_and_the_one_with_errors_has_some(self):
        task = build_precision()
        created = self.make(
            task,
            perfect=True,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "TP1", "seconds": 60}, {"key": "missed_gate", "gate": "TP2"}],
        )
        self.assertEqual([item["kind"] for item in created["flights"]], ["perfect", "errors"])
        perfect, errors = self.track(created, "perfect"), self.track(created, "errors")
        self.assertTrue(perfect.calculator_finished and errors.calculator_finished)
        # The rules of the precision task: a flight without errors has no penalty points, and the points are penalties
        self.assertEqual(perfect.score, 0)
        self.assertGreater(errors.score, 0)
        statuses = {item["kind"]: item for item in test_flights.test_flights_status(task.navigation_task)}
        self.assertEqual(statuses["perfect"]["state"], "scored")
        self.assertEqual(statuses["errors"]["score"], errors.score)
        self.assertTrue(
            ScoreLogEntry.objects.filter(contestant_id=created["flights"][1]["contestant_id"], gate="TP2").exists()
        )

    def test_a_flight_starting_in_the_future_is_moved_to_the_past_and_scored(self):
        """A track that has not been flown yet cannot be scored (its positions are not processed before their time)."""
        task = build_precision()
        start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2)
        created = self.make(task, perfect=True, with_errors=False, start_time=start)
        self.assertLessEqual(
            created["start_time"], datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=3)
        )
        self.assertEqual(created["start_time_requested"], start)
        self.assertIn("in the future", created["notes"][0])
        track = self.track(created, "perfect")
        self.assertTrue(track.calculator_finished)
        self.assertEqual(track.score, 0)

    def test_the_default_is_the_start_time_of_the_task_at_70_knots(self):
        task = build_precision()
        task.navigation_task.start_time = START
        task.navigation_task.save()
        created = test_flights.create_test_flights(task.navigation_task, perfect=True, with_errors=False, seed=1)
        self.assertEqual(created["start_time"], START)
        self.assertEqual(created["notes"], [])
        self.assertEqual(created["air_speed"], 70)
        contestant = Contestant.objects.get(pk=created["flights"][0]["contestant_id"])
        self.assertEqual(contestant.air_speed, 70)
        self.assertEqual(contestant.starting_point_time.replace(microsecond=0), START)
        self.assertTrue(self.track(created, "perfect").calculator_finished)


class ContractTest(Scoring, TransactionTestCase):
    def test_a_skipped_declared_point_costs_what_the_catalogue_says(self):
        task = build_contract()
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "skipped_point", "point": "D"}], seed=5
        )
        for flight in created["flights"]:
            self.assertIn("D", flight["declaration_created"]["declared_sequence"])
        declared = created["flights"][0]["declaration_created"]["declared_sequence"]
        self.assertEqual(declared, created["flights"][1]["declaration_created"]["declared_sequence"])
        points = len(declared) - 2  # not MP and FP
        perfect, errors = self.track(created, "perfect"), self.track(created, "errors")
        # V = points flown in order less the points not flown (one), Vmax is the perfect flight's number of points
        perfect_q = oracle.q_contract_navigation(points, points, [0, 0, 0])
        errors_q = oracle.q_contract_navigation(points - 2, points, [0, 0, 0])
        expected = oracle.final_scores([perfect_q, errors_q])
        self.assertEqual(expected[0], 1000)
        self.assertEqual((perfect.score, errors.score), tuple(expected))

    def test_the_mp_late_costs_points(self):
        task = build_contract()
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "time_offset", "gate": "MP", "seconds": 20}]
        )
        points = len(created["flights"][0]["declaration_created"]["declared_sequence"]) - 2
        expected = oracle.final_scores(
            [
                oracle.q_contract_navigation(points, points, [0, 0, 0]),
                oracle.q_contract_navigation(points, points, [0, 20, 0]),
            ]
        )
        self.assertEqual((self.track(created, "perfect").score, self.track(created, "errors").score), tuple(expected))


class HuntTest(Scoring, TransactionTestCase):
    def test_a_skipped_target_and_a_late_timed_point(self):
        task = build_hunt(TURNPOINT_HUNT)
        created = self.make(
            task,
            perfect=True,
            with_errors=True,
            errors=[{"key": "skipped_point", "point": "A"}, {"key": "time_offset", "gate": "CP2", "seconds": 25}],
            seed=4,
        )
        declaration = created["flights"][0]["declaration_created"]
        sequence = declaration["declared_sequence"]
        targets = [name for name in sequence if name in HUNT_TARGETS]
        self.assertIn("A", targets)
        values = [HUNT_TARGETS[name][2] for name in targets]
        flown = [HUNT_TARGETS[name][2] for name in targets if name != "A"]
        perfect = oracle.q_turnpoint_hunt(values, [0, 0, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True)
        errors = oracle.q_turnpoint_hunt(flown, [0, 25, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=False)
        expected = oracle.final_scores([perfect, errors])
        self.assertEqual((self.track(created, "perfect").score, self.track(created, "errors").score), tuple(expected))


class CircleTest(Scoring, TransactionTestCase):
    def test_a_varying_radius_scores_by_rmin_over_rmax(self):
        task = build_circle()
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "radius_varies", "rmin_m": 400, "rmax_m": 600}]
        )
        self.assertEqual(self.track(created, "perfect").score, oracle.circle_final_score(500, 500))
        # Rmin / Rmax is 2/3 of 500 less 250: the circle is a polygon of one sample a second, which gives a point or two
        self.assertAlmostEqual(self.track(created, "errors").score, oracle.circle_final_score(400, 600), delta=2)

    def test_a_circle_beside_the_centre_scores_nothing(self):
        task = build_circle()
        created = self.make(
            task, perfect=False, with_errors=True, errors=[{"key": "circle_beside_centre", "metres": 1200}]
        )
        self.assertEqual(
            self.track(created, "errors").score, oracle.circle_final_score(500, 500, centre_outside_circle=True)
        )
        self.assertEqual(self.track(created, "errors").score, 0)


class DurationTest(Scoring, TransactionTestCase):
    def test_a_short_flight_scores_by_the_time_airborne(self):
        task = build_duration()
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "short_flight", "minutes": 5}], seed=1
        )
        expected = oracle.final_scores([oracle.q_duration(600), oracle.q_duration(300)])
        self.assertEqual(expected, [1000, 500])
        self.assertEqual(self.track(created, "perfect").score, 1000)
        self.assertAlmostEqual(self.track(created, "errors").score, 500, delta=5)

    def test_landing_outside_the_area_is_penalised(self):
        task = build_duration()
        created = self.make(task, perfect=True, with_errors=True, errors=[{"key": "landing_outside_area"}], seed=1)
        self.assertEqual(self.track(created, "perfect").score, 1000)
        self.assertLess(self.track(created, "errors").score, 1000)
        outside = ScoreLogEntry.objects.filter(
            contestant_id=created["flights"][1]["contestant_id"], score_type="duration_landing_area_outside"
        )
        self.assertTrue(outside.exists())
        self.assertFalse(
            ScoreLogEntry.objects.filter(
                contestant_id=created["flights"][0]["contestant_id"], score_type="duration_landing_area_outside"
            ).exists()
        )


class PokerTest(Scoring, TransactionTestCase):
    def test_a_skipped_gate_is_a_card_not_collected(self):
        task = build_poker()
        created = self.make(task, perfect=True, with_errors=True, errors=[{"key": "skipped_gate", "gate": "TP1"}])
        cards = {
            kind: PlayingCard.objects.filter(contestant_id=item["contestant_id"])
            for kind, item in ((flight["kind"], flight) for flight in created["flights"])
        }
        self.assertEqual(sorted(cards["perfect"].values_list("waypoint_name", flat=True)), ["FP", "SP", "TP1", "TP2"])
        self.assertEqual(sorted(cards["errors"].values_list("waypoint_name", flat=True)), ["FP", "SP", "TP2"])

    def test_the_cards_of_a_flight_scored_afterwards_are_dated_at_the_gates(self):
        """
        An uploaded track is scored after the flight: its cards must still be dated when the gates were crossed (the
        same as live), so the map's replay deals them during the flight, one by one.
        """
        task = build_poker()
        created = self.make(task, perfect=True, with_errors=False)
        contestant = Contestant.objects.get(pk=created["flights"][0]["contestant_id"])
        entries = ScoreLogEntry.objects.filter(contestant=contestant, message__startswith="Received card").order_by(
            "time"
        )
        self.assertEqual(sorted(entries.values_list("gate", flat=True)), ["FP", "SP", "TP1", "TP2"])
        track = contestant.get_track().order_by("time")
        first, last = track.first().time, track.last().time
        for entry in entries:
            # Within the flight (in 2020), not when it was scored
            self.assertTrue(first <= entry.time <= last, f"{entry.gate} dealt at {entry.time}, flight {first}-{last}")
            self.assertEqual(entry.trackannotation_set.get().time, entry.time)
            self.assertEqual(PlayingCard.objects.get(contestant=contestant, waypoint_name=entry.gate).time, entry.time)
        # Dealt in the order the gates were flown, not all at once when the scoring finished
        self.assertEqual(list(entries.values_list("gate", flat=True)), ["SP", "TP1", "TP2", "FP"])


# ---------------------------------------------------------------------------------------------------------------------
# The errors that can be chosen
# ---------------------------------------------------------------------------------------------------------------------


class AvailableErrorsTest(Queued, TestCase):
    def keys(self, task):
        return [error["key"] for error in test_flights.available_errors(task.navigation_task)]

    def test_every_family_has_its_errors(self):
        self.assertEqual(self.keys(build_precision()), ["time_offset", "missed_gate", "wide_of_gate"])
        self.assertEqual(self.keys(build_contract()), ["time_offset", "missed_gate", "wide_of_gate", "skipped_point"])
        self.assertEqual(
            self.keys(build_hunt(TURNPOINT_HUNT)), ["time_offset", "missed_gate", "wide_of_gate", "skipped_point"]
        )
        self.assertEqual(self.keys(build_circle()), ["radius_varies", "circle_beside_centre"])
        self.assertEqual(self.keys(build_duration()), ["short_flight", "landing_outside_area"])
        self.assertEqual(self.keys(build_poker()), ["skipped_gate"])

    def test_the_default_seconds_fit_the_default_gate_and_are_lowered_when_the_first_leg_is_short(self):
        def default_seconds(task):
            late = {error["key"]: error for error in test_flights.available_errors(task.navigation_task)}["time_offset"]
            return late["parameters"][1]["default"]

        self.assertEqual(default_seconds(build_precision()), 30)
        curved = build_task(precision_route_geojson(curved=["TP1"]), name="Curved task")
        self.assertEqual(default_seconds(curved), 30)
        short = build_task(
            precision_route_geojson(legs=((90.0, 1000.0), (160.0, 5000.0), (90.0, 6000.0))), name="Short first leg"
        )
        lowered = default_seconds(short)
        self.assertLess(lowered, 30)
        # and what is offered is accepted
        self.make(
            short,
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "SP", "seconds": lowered}],
        )

    def test_the_parameters_are_plain_data_with_defaults_and_the_valid_gates(self):
        errors = {error["key"]: error for error in test_flights.available_errors(build_precision().navigation_task)}
        late = errors["time_offset"]
        self.assertEqual({"key", "label", "description", "parameters"}, set(late))
        gate, seconds = late["parameters"]
        self.assertEqual((gate["name"], gate["type"], gate["choices"]), ("gate", "gate", ["SP", "TP1", "TP2", "FP"]))
        self.assertEqual((seconds["name"], seconds["type"], seconds["default"]), ("seconds", "seconds", 30))
        self.assertEqual(errors["wide_of_gate"]["parameters"][1]["type"], "metres")
        contract = {error["key"]: error for error in test_flights.available_errors(build_contract().navigation_task)}
        self.assertEqual(contract["time_offset"]["parameters"][0]["choices"], ["SP", "MP", "FP"])
        self.assertEqual(contract["skipped_point"]["parameters"][0]["choices"], ["A", "B", "C", "D"])
        circle = {error["key"]: error for error in test_flights.available_errors(build_circle().navigation_task)}
        self.assertEqual(
            [(p["name"], p["default"]) for p in circle["radius_varies"]["parameters"]],
            [("rmin_m", 400), ("rmax_m", 600)],
        )

    def test_the_landing_task_has_no_errors_and_the_flight_with_errors_is_refused(self):
        # The landing task is built like the one of the synthetic flight tests
        from display.calculators.tests.test_synthetic_flight_tool import LandingFlightTest

        task = LandingFlightTest().build()
        self.assertEqual(test_flights.available_errors(task.navigation_task), [])
        with self.assertRaisesMessage(ValidationError, "no errors to choose from"):
            self.make(task, perfect=False, with_errors=True, errors=[{"key": "time_offset"}])

    def test_every_task_type_of_the_registry_gets_a_deliberate_answer(self):
        """Walks the registry: a type must be in a family of errors, or have none on purpose."""
        from display.services.synthetic_flight_choices import GENERATORS

        for definition in (*TASK_TYPE_REGISTRY.values(), UNSPECIFIED_TASK_TYPE):
            with self.subTest(task_type=definition.key or "unspecified"):
                self.assertIn(GENERATORS[definition.key], test_flights._FAMILY_OF_GENERATOR)
        self.assertEqual(
            {test_flights._FAMILY_OF_GENERATOR[GENERATORS[d.key]] for d in TASK_TYPE_REGISTRY.values()},
            {
                test_flights.GATE_TIMED,
                test_flights.CONTRACT,
                test_flights.HUNT,
                test_flights.CIRCLE_FAMILY,
                test_flights.DURATION_FAMILY,
                test_flights.POKER_FAMILY,
                test_flights.NO_ERRORS,
            },
        )

    def test_every_error_of_every_family_makes_a_flight(self):
        """Each error of the lists, with its default parameters, is accepted by the generator."""
        for builder in (
            build_precision,
            build_contract,
            lambda: build_hunt(TURNPOINT_HUNT),
            build_circle,
            build_duration,
            build_poker,
        ):
            task = builder()
            for error in test_flights.available_errors(task.navigation_task):
                with self.subTest(task=task.navigation_task.name, error=error["key"]):
                    parameters = {item["name"]: item["default"] for item in error["parameters"]}
                    created = self.make(
                        task, perfect=False, with_errors=True, errors=[{"key": error["key"], **parameters}]
                    )
                    self.assertEqual(len(created["flights"]), 1)
                    self.assertEqual(self.queue.call_args[0][0][0], created["flights"][0]["contestant_id"])


# ---------------------------------------------------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------------------------------------------------


class ValidationTest(Queued, TestCase):
    def assertRefused(self, task, message, **arguments):
        before = Contestant.objects.count()
        with self.assertRaisesMessage(ValidationError, message):
            self.make(task, **arguments)
        self.assertEqual(Contestant.objects.count(), before)
        self.queue.assert_not_called()

    def test_no_flight_selected(self):
        self.assertRefused(build_precision(), "Choose at least one flight", perfect=False, with_errors=False)

    def test_with_errors_without_errors(self):
        self.assertRefused(build_precision(), "Choose at least one error", perfect=False, with_errors=True, errors=[])

    def test_an_unknown_error_key_lists_the_valid_ones(self):
        self.assertRefused(
            build_precision(),
            "'no_such_error' is not an error of this type of task. The errors that can be chosen are: time_offset",
            perfect=False,
            with_errors=True,
            errors=[{"key": "no_such_error"}],
        )

    def test_an_error_of_another_family_is_refused(self):
        self.assertRefused(
            build_precision(),
            "'radius_varies' is not an error of this type of task",
            perfect=False,
            with_errors=True,
            errors=[{"key": "radius_varies", "rmin_m": 1, "rmax_m": 2}],
        )

    def test_an_unknown_gate_lists_the_valid_ones(self):
        self.assertRefused(
            build_precision(),
            "'XX' is not a valid gate with a time for this task. The ones that can be used are: SP, TP1, TP2, FP",
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "XX", "seconds": 10}],
        )
        self.assertRefused(
            build_contract(),
            "'Z' is not a valid point for this task",
            perfect=False,
            with_errors=True,
            errors=[{"key": "skipped_point", "point": "Z"}],
        )

    def test_a_bad_parameter(self):
        task = build_precision()
        self.assertRefused(
            task,
            "Seconds must be a number",
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "TP1", "seconds": "soon"}],
        )
        self.assertRefused(
            task,
            "Seconds must not be zero",
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "TP1", "seconds": 0}],
        )
        self.assertRefused(
            build_circle(),
            "Rmin must be less than Rmax",
            perfect=False,
            with_errors=True,
            errors=[{"key": "radius_varies", "rmin_m": 600, "rmax_m": 400}],
        )
        self.assertRefused(
            build_duration(),
            "The minutes must be more than zero",
            perfect=False,
            with_errors=True,
            errors=[{"key": "short_flight", "minutes": -3}],
        )

    def families(self):
        return {
            "gate timed": build_precision(),
            "contract": build_contract(),
            "hunt": build_hunt(TURNPOINT_HUNT),
            "circle": build_circle(),
            "duration": build_duration(),
        }

    def test_every_number_of_every_error_has_limits_and_a_default_within_them(self):
        numbers = 0
        for family, task in self.families().items():
            for error in test_flights.available_errors(task.navigation_task):
                for parameter in error["parameters"]:
                    if parameter["type"] not in ("seconds", "metres", "minutes"):
                        continue
                    numbers += 1
                    with self.subTest(family=family, error=error["key"], parameter=parameter["name"]):
                        self.assertIn("min", parameter)
                        self.assertIn("max", parameter)
                        self.assertLess(parameter["min"], parameter["max"])
                        self.assertTrue(parameter["min"] <= parameter["default"] <= parameter["max"])
        self.assertEqual(numbers, 10)  # seconds and metres of three families, rmin, rmax, the centre shift, minutes

    def test_a_number_outside_its_limits_is_refused_before_anything_is_made(self):
        for family, task in self.families().items():
            for error in test_flights.available_errors(task.navigation_task):
                for parameter in error["parameters"]:
                    if parameter["type"] not in ("seconds", "metres", "minutes"):
                        continue
                    request = {
                        item["name"]: item["default"] for item in error["parameters"]
                    } | {"key": error["key"]}
                    for value in (parameter["min"] - 1, parameter["max"] + 1, 10**9):
                        with self.subTest(family=family, error=error["key"], parameter=parameter["name"], value=value):
                            request[parameter["name"]] = value
                            if request.get("rmin_m") and request.get("rmax_m") and request["rmin_m"] >= request["rmax_m"]:
                                continue
                            self.assertRefused(
                                task, "must be", perfect=False, with_errors=True, errors=[dict(request)]
                            )

    def test_a_huge_number_of_minutes_is_refused_with_the_limit_of_the_task(self):
        self.assertRefused(
            build_duration(),
            "The minutes must be between 1 and 285 min for this task (it is 1000000 min)",
            perfect=False,
            with_errors=True,
            errors=[{"key": "short_flight", "minutes": 1000000}],
        )
        short = build_duration(maximum_task_duration_minutes=6)
        self.assertRefused(
            short,
            "The minutes must be between 1 and 6 min for this task (it is 7 min)",
            perfect=False,
            with_errors=True,
            errors=[{"key": "short_flight", "minutes": 7}],
        )
        (minutes,) = test_flights.available_errors(short.navigation_task)[0]["parameters"]
        self.assertEqual((minutes["min"], minutes["max"], minutes["default"]), (1, 6, 5))

    def test_the_longest_short_flight_is_made_and_ends_before_now(self):
        task = build_duration()
        errors = [{"key": "short_flight", "minutes": 285}]
        created = self.make(task, perfect=False, with_errors=True, errors=errors, start_time=None)
        flight = created["flights"][0]
        contestant = Contestant.objects.get(pk=flight["contestant_id"])
        # Take-off and 285 minutes later are in the past, whatever the start time of the task
        self.assertLess(contestant.takeoff_time + datetime.timedelta(minutes=285), datetime.datetime.now(datetime.timezone.utc))
        self.assertTrue(created["notes"])

    def test_a_request_with_very_many_errors_is_refused(self):
        errors = [{"key": "missed_gate", "gate": "TP1"}] * (test_flights.MAXIMUM_ERRORS + 1)
        self.assertRefused(build_precision(), "at most 20 errors", perfect=False, with_errors=True, errors=errors)

    def test_a_flight_has_a_hard_limit_of_positions_that_the_generator_keeps(self):
        from display.services.synthetic_flight import FlightTooLongError, Knot, Plan, sample_plan
        from display.utilities.coordinate_utilities import Projector

        plan = Plan([Knot(0.0, 0.0, 0.0), Knot(1000.0, 0.0, 10**8)], Projector(60.0, 11.0), START)
        with self.assertRaisesMessage(FlightTooLongError, "more than the 25,000 that a flight may have"):
            sample_plan(plan)

    def test_a_single_error_can_only_be_chosen_once(self):
        self.assertRefused(
            build_circle(),
            "can only be chosen once",
            perfect=False,
            with_errors=True,
            errors=[
                {"key": "circle_beside_centre", "metres": 1200},
                {"key": "circle_beside_centre", "metres": 1500},
            ],
        )

    def test_a_flight_that_cannot_be_made_is_a_message_and_changes_nothing(self):
        # 4000 s late at SP does not fit before TP1 (the legs are at most 150 s): said in words, not as a generator error
        task = build_precision()
        before = (Contestant.objects.count(), Person.objects.count(), Team.objects.count(), Aeroplane.objects.count())
        with self.assertRaises(ValidationError) as raised:
            self.make(
                task,
                perfect=True,
                with_errors=True,
                errors=[{"key": "time_offset", "gate": "SP", "seconds": 4000}],
            )
        message = str(raised.exception)
        self.assertRegex(
            message,
            r"SP cannot be 4000 s late: the next timed point, TP1, is only \d+ s after it\. Choose less than \d+ s\.",
        )
        self.assertNotIn("Deviations do not fit", message)
        self.assertNotIn("The flight cannot be made", message)
        # The perfect flight was made before the one with errors failed: nothing of it is left
        self.assertEqual(
            before, (Contestant.objects.count(), Person.objects.count(), Team.objects.count(), Aeroplane.objects.count())
        )
        self.assertFalse(contestants_of_test_flights(task).exists())
        self.queue.assert_not_called()

    def test_a_curved_first_leg_takes_a_late_start_point(self):
        task = build_task(precision_route_geojson(curved=["TP1"]), name="Curved task")
        created = self.make(
            task,
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "SP", "seconds": 30}],
        )
        self.assertEqual([flight["kind"] for flight in created["flights"]], ["errors"])
        self.assertEqual(contestants_of_test_flights(task).count(), 1)

    def test_an_early_gate_that_does_not_fit_is_a_message(self):
        self.assertRefused(
            build_precision(),
            "SP cannot be 500 s early: the previous timed point, the lead-in, is only 60 s before it. Choose less than 60 s.",
            perfect=False,
            with_errors=True,
            errors=[{"key": "time_offset", "gate": "SP", "seconds": -500}],
        )

    def test_bad_air_speed_and_start_time(self):
        task = build_precision()
        self.assertRefused(task, "air speed must be between", perfect=True, with_errors=False, air_speed=3)
        self.assertRefused(task, "air speed must be a number", perfect=True, with_errors=False, air_speed="fast")
        self.assertRefused(task, "start time must be a date", perfect=True, with_errors=False, start_time="noon")


# ---------------------------------------------------------------------------------------------------------------------
# Creating again, and removing
# ---------------------------------------------------------------------------------------------------------------------


class ReplaceTest(Queued, TestCase):
    def test_the_test_contestant_is_marked_named_and_scheduled(self):
        task = build_precision()
        created = self.make(task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        perfect, errors = (Contestant.objects.get(pk=item["contestant_id"]) for item in created["flights"])
        for contestant in (perfect, errors):
            self.assertTrue(contestant.is_test_flight)
            self.assertTrue(contestant.schedule_locked)
            self.assertEqual((contestant.wind_speed, contestant.wind_direction), (0, 0))
            self.assertEqual(contestant.air_speed, 70)
            self.assertEqual(contestant.starting_point_time, START)
            self.assertEqual(
                contestant.takeoff_time,
                START - datetime.timedelta(minutes=task.navigation_task.minutes_to_starting_point),
            )
            self.assertLess(contestant.tracker_start_time, contestant.takeoff_time)
            self.assertTrue(contestant.tracker_device_id.startswith("test-flight-"))
            self.assertTrue(
                ContestTeam.objects.filter(contest=task.contest, team=contestant.team).exists(),
                "registered in the contest like any team",
            )
            person = contestant.team.crew.member1
            self.assertTrue(person.email.endswith("@test-flight.invalid"))
            self.assertTrue(contestant.team.aeroplane.registration.startswith("TEST-"))
        self.assertEqual(str(perfect.team.crew.member1), "Test pilot (perfect flight)")
        self.assertEqual(str(errors.team.crew.member1), "Test pilot (with errors)")
        self.assertNotEqual(perfect.tracker_device_id, errors.tracker_device_id)
        self.assertIn(
            (perfect.pk, "perfect"),
            [(item["contestant_id"], item["kind"]) for item in test_flights.test_flights_status(task.navigation_task)],
        )

    def test_the_answer_says_in_plain_words_what_was_made(self):
        """The organiser reads a summary: the number of flights, the local time, and the errors in words."""
        task = build_precision()
        Contest.objects.filter(pk=task.navigation_task.contest_id).update(time_zone="Europe/Oslo")
        task.navigation_task.contest.refresh_from_db()
        created = self.make(
            task,
            perfect=True,
            with_errors=True,
            errors=[
                {"key": "time_offset", "gate": "TP1", "seconds": 26},
                {"key": "time_offset", "gate": "TP2", "seconds": -1},
                {"key": "missed_gate", "gate": "TP2"},
                {"key": "wide_of_gate", "gate": "SP", "metres": -300},
            ],
        )
        self.assertEqual(
            created["summary"],
            "2 test flights were made, with the starting point at 10:11 on 1 August 2020 (Europe/Oslo) and an air "
            "speed of 70 knots. They are scored in the background like uploaded flights.",
        )
        perfect, errors = created["flights"]
        self.assertEqual(perfect["summary"], ["Flies the task without errors."])
        self.assertEqual(
            errors["summary"],
            [
                "Crosses TP1 26 seconds late.",
                "Crosses TP2 1 second early.",
                "Misses TP2.",
                "Passes SP 300 m to the left of its middle.",
            ],
        )
        for line in [created["summary"], *perfect["summary"], *errors["summary"]]:
            self.assertNotIn("legacy_", line)
            self.assertNotIn("+00:00", line)

    def test_offsets_of_the_same_gate_are_described_by_their_sum(self):
        """The flight adds the offsets of a gate up (synthetic_flight), so the summary does too."""
        task = build_precision()
        chosen = test_flights._translate_errors(
            task.navigation_task,
            [
                {"key": "time_offset", "gate": "TP1", "seconds": 30},
                {"key": "wide_of_gate", "gate": "SP", "metres": 200},
                {"key": "time_offset", "gate": "TP1", "seconds": -10},
                {"key": "time_offset", "gate": "TP2", "seconds": 30},
                {"key": "missed_gate", "gate": "FP"},
                {"key": "time_offset", "gate": "TP2", "seconds": -30},
                {"key": "wide_of_gate", "gate": "SP", "metres": -200},
            ],
        )
        self.assertEqual(
            chosen.summary_lines(),
            [
                "Crosses TP1 20 seconds late.",
                "Passes SP through its middle (the offsets chosen for it cancel out).",
                "Crosses TP2 on time (the offsets chosen for it cancel out).",
                "Misses FP.",
            ],
        )

    def test_a_moved_start_is_explained_in_local_time(self):
        task = build_precision()
        Contest.objects.filter(pk=task.navigation_task.contest_id).update(time_zone="Europe/Oslo")
        task.navigation_task.contest.refresh_from_db()
        start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2)
        created = self.make(task, perfect=True, with_errors=False, start_time=start)
        (note,) = created["notes"]
        self.assertIn("(Europe/Oslo)", note)
        self.assertNotIn("+00:00", note)

    def test_a_task_of_the_same_contest_reuses_the_test_pilot(self):
        task = build_precision()
        first = self.make(task, perfect=True, with_errors=False)
        other = build_task(precision_route_geojson(), name="Second task")
        # Move the other task into the first task's contest
        other.navigation_task.contest = task.contest
        other.navigation_task.save()
        second = self.make(other, perfect=True, with_errors=False)
        team_ids = {Contestant.objects.get(pk=item["flights"][0]["contestant_id"]).team_id for item in (first, second)}
        self.assertEqual(len(team_ids), 1)
        self.assertEqual(pilots_of_test_flights(task.contest).count(), 1)
        # Removing one task's test flights keeps the pilot for the other
        test_flights.remove_test_flights(task.navigation_task)
        self.assertEqual(pilots_of_test_flights(task.contest).count(), 1)
        test_flights.remove_test_flights(other.navigation_task)
        self.assertEqual(pilots_of_test_flights(task.contest).count(), 0)

    def test_making_them_again_replaces_the_ones_of_the_same_kind(self):
        task = build_precision()
        errors = [{"key": "missed_gate", "gate": "TP1"}]
        first = self.make(task, perfect=True, with_errors=True, errors=errors)
        second = self.make(task, perfect=True, with_errors=False)
        flights = Contestant.objects.filter(navigation_task=task.navigation_task, is_test_flight=True)
        self.assertEqual(flights.count(), 2)
        # The perfect one was replaced, the one with errors was not asked for and stays
        self.assertFalse(Contestant.objects.filter(pk=first["flights"][0]["contestant_id"]).exists())
        self.assertTrue(Contestant.objects.filter(pk=first["flights"][1]["contestant_id"]).exists())
        self.assertTrue(Contestant.objects.filter(pk=second["flights"][0]["contestant_id"]).exists())
        self.make(task, perfect=True, with_errors=True, errors=errors)
        self.assertEqual(
            Contestant.objects.filter(navigation_task=task.navigation_task, is_test_flight=True).count(), 2
        )
        self.assertEqual(pilots_of_test_flights(task.contest).count(), 2)
        self.assertEqual(planes_of_test_flights(task.contest).count(), 2)

    def test_removing_deletes_the_traccar_devices_of_the_test_flights(self):
        task = build_precision()
        self.make(task, perfect=True, with_errors=False)
        TraccarMock.delete_device.reset_mock()
        with patch.object(TraccarMock, "get_device", return_value={"id": 77}) as get_device:
            test_flights.remove_test_flights(task.navigation_task)
        looked_up = [call.args[0] for call in get_device.call_args_list]
        self.assertIn(f"test-flight-{task.navigation_task.pk}-perfect", looked_up)
        TraccarMock.delete_device.assert_called_with(77)
        self.assertGreaterEqual(
            TraccarMock.delete_device.call_count, 2
        )  # the tracker, and the pilot's app and simulator ids

    def test_a_refused_request_leaves_the_flights_there_are(self):
        task = build_precision()
        first = self.make(task, perfect=True, with_errors=False)
        with self.assertRaises(ValidationError):
            self.make(
                task, perfect=True, with_errors=True, errors=[{"key": "time_offset", "gate": "SP", "seconds": 4000}]
            )
        self.assertTrue(Contestant.objects.filter(pk=first["flights"][0]["contestant_id"]).exists())

    def test_the_same_seed_gives_the_same_declaration_to_both_flights(self):
        task = build_hunt(TURNPOINT_HUNT)
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "time_offset", "gate": "CP2", "seconds": 25}], seed=9
        )
        perfect, errors = (item["declaration_created"] for item in created["flights"])
        self.assertEqual(perfect["declared_sequence"], errors["declared_sequence"])
        self.assertEqual(created["seed"], 9)


class QueueingTest(Queued, TestCase):
    def test_only_the_flights_that_were_not_accepted_are_marked_failed(self):
        task = build_precision()
        self.queue.side_effect = [None, ConnectionError("down")]  # the first is accepted, the second is not
        with self.assertRaises(test_flights.TestFlightsUnavailable):
            self.make(task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        states = {item["kind"]: item["state"] for item in test_flights.test_flights_status(task.navigation_task)}
        self.assertEqual(states, {"perfect": "queued", "errors": "failed"})

    def test_the_contest_is_locked_before_anything_is_read_or_removed(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        task = build_precision()
        self.make(task, perfect=True, with_errors=False)
        with CaptureQueriesContext(connection) as queries:
            self.make(task, perfect=True, with_errors=False)
        sql = [query["sql"] for query in queries.captured_queries]
        locked = next(index for index, text in enumerate(sql) if "FOR UPDATE" in text and "`display_contest`" in text)
        first_change = next(index for index, text in enumerate(sql) if text.startswith(("DELETE", "INSERT")))
        self.assertLess(locked, first_change)
        reads_of_test_contestants = [
            index for index, text in enumerate(sql) if "`display_contestant`" in text and "is_test_flight" in text
        ]
        self.assertTrue(all(locked < index for index in reads_of_test_contestants))


class RemovalLockTest(Queued, TestCase):
    def test_a_removal_locks_the_contest_before_it_reads_the_test_contestants(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        task = build_precision()
        self.make(task, perfect=True, with_errors=False)
        with CaptureQueriesContext(connection) as queries:
            test_flights.remove_test_flights(task.navigation_task)
        sql = [query["sql"] for query in queries.captured_queries]
        locked = next(index for index, text in enumerate(sql) if "FOR UPDATE" in text and "`display_contest`" in text)
        reads = [index for index, text in enumerate(sql) if "`display_contestant`" in text]
        self.assertTrue(reads)
        self.assertTrue(all(locked < index for index in reads))


class RemoveTest(Scoring, TransactionTestCase):
    def test_removing_leaves_nothing_of_the_flights_and_the_real_contestants_alone(self):
        from display.services.synthetic_flight_choices import positions_to_gpx, synthetic_flight_for

        task = build_precision()
        real = Contestant.objects.get(pk=task.contestant.pk)
        # Scored as an upload is, which also writes the results of the contest (run_flight does not)
        import_gpx_track(real.pk, positions_to_gpx(synthetic_flight_for(real, seed=1).positions))
        real_score = ContestantTrack.objects.get(contestant=real).score

        def real_rows():
            return tuple(
                sorted(model.objects.filter(team=real.team).values_list("pk", "points", flat=False))
                for model in (TeamTestScore, TaskSummary)
            ) + (tuple(ContestSummary.objects.filter(team=real.team).values_list("pk", flat=True)),)

        real_before = real_rows()
        self.assertTrue(any(real_before), "the real contestant has results of its own to keep")
        navigation_task = task.navigation_task
        created = self.make(
            task, perfect=True, with_errors=True, errors=[{"key": "time_offset", "gate": "TP1", "seconds": 60}]
        )
        test_team_ids = [Contestant.objects.get(pk=item["contestant_id"]).team_id for item in created["flights"]]
        test_pks = [item["contestant_id"] for item in created["flights"]]
        # They took part in the results of the task
        self.assertTrue(TeamTestScore.objects.filter(team_id__in=test_team_ids).exists())
        self.assertTrue(TaskSummary.objects.filter(team_id__in=test_team_ids).exists())
        self.assertTrue(ContestSummary.objects.filter(team_id__in=test_team_ids).exists())
        self.assertTrue(ScoreLogEntry.objects.filter(contestant_id__in=test_pks).exists())

        self.assertEqual(test_flights.remove_test_flights(navigation_task), 2)

        self.assertFalse(contestants_of_test_flights(task).exists())
        self.assertFalse(ContestantTrack.objects.filter(contestant_id__in=test_pks).exists())
        self.assertFalse(ScoreLogEntry.objects.filter(contestant_id__in=test_pks).exists())
        self.assertFalse(PlayingCard.objects.filter(contestant_id__in=test_pks).exists())
        self.assertFalse(TeamTestScore.objects.filter(team_id__in=test_team_ids).exists())
        self.assertFalse(TaskSummary.objects.filter(team_id__in=test_team_ids).exists())
        self.assertFalse(ContestSummary.objects.filter(team_id__in=test_team_ids).exists())
        self.assertFalse(Team.objects.filter(pk__in=test_team_ids).exists())
        self.assertFalse(ContestTeam.objects.filter(team_id__in=test_team_ids).exists())
        self.assertFalse(pilots_of_test_flights(task.contest).exists())
        self.assertFalse(planes_of_test_flights(task.contest).exists())
        # The real contestant, its score and its results are as they were
        self.assertTrue(Contestant.objects.filter(pk=real.pk).exists())
        self.assertEqual(ContestantTrack.objects.get(contestant=real).score, real_score)
        self.assertEqual(real_rows(), real_before)
        self.assertEqual(test_flights.test_flights_status(navigation_task), [])
        self.assertEqual(test_flights.remove_test_flights(navigation_task), 0)

    def test_a_quality_task_is_renormalised_when_the_test_flights_go(self):
        """A test flight takes part in the scoring (it moves Qmax), so its removal gives the real flights their score back."""
        from display.calculators.tests.flight_simulator import run_flight
        from display.services.synthetic_flight_choices import synthetic_flight_for

        task = build_duration()
        real = Contestant.objects.get(pk=task.contestant.pk)
        run_flight(real, synthetic_flight_for(real, seed=1, airborne_minutes=5).positions)
        alone = ContestantTrack.objects.get(contestant=real).score
        self.make(task, perfect=True, with_errors=False, seed=1)  # 10 minutes airborne: the best flight now
        self.assertLess(ContestantTrack.objects.get(contestant=real).score, alone)
        test_flights.remove_test_flights(task.navigation_task)
        self.assertEqual(ContestantTrack.objects.get(contestant=real).score, alone)


# ---------------------------------------------------------------------------------------------------------------------
# Capacity
# ---------------------------------------------------------------------------------------------------------------------


@override_settings(DEFAULT_FREE_CONTESTANT_LIMIT=1, ACCESS_ENFORCEMENT_MODE="enforce")
class CapacityTest(Queued, TestCase):
    def setUp(self):
        super().setUp()
        self.task = build_precision()
        self.contest = self.task.contest
        owner = MyUser.objects.create(email="owner-of-test-flights@example.com")
        Person.objects.create(first_name="Owner", last_name="Organiser", email=owner.email)
        self.contest.created_by = owner
        self.contest.save()
        # The guest pilot of the contest uses its one place
        self.real = Contestant.objects.get(pk=self.task.contestant.pk)
        ContestUsageLedger.objects.create(
            contest=self.contest,
            pilot=self.real.team.crew.member1,
            kind=ContestUsageLedger.CONTEST_PILOT_STARTED,
            navigation_task=self.task.navigation_task,
            team=self.real.team,
            contestant=self.real,
        )
        ContestUsageLedger.objects.create(
            contest=self.contest,
            navigation_task=self.task.navigation_task,
            pilot=self.real.team.crew.member1,
            kind=ContestUsageLedger.TASK_PILOT_STARTED,
            team=self.real.team,
            contestant=self.real,
        )

    def other_team(self):
        person = Person.objects.create(first_name="Guest", last_name="Two", email="guest-two@example.com")
        return Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration="LN-GST2")
        )

    def real_contestant_for(self, team, number=7):
        return Contestant.objects.create(
            team=team,
            navigation_task=self.task.navigation_task,
            contestant_number=number,
            takeoff_time=START,
            tracker_start_time=START - datetime.timedelta(minutes=20),
            finished_by_time=START + datetime.timedelta(hours=2),
            tracker_device_id="guest-two-device",
        )

    def test_the_limit_is_in_force_for_a_second_real_pilot(self):
        self.assertEqual(resolve_contest_access(self.contest).contestant_limit, 1)
        second = self.real_contestant_for(self.other_team())
        with self.assertRaises(Exception) as caught:
            assert_can_start_contestant(second)
        self.assertIn("pilot capacity", str(caught.exception))

    def test_a_contest_at_its_limit_can_still_make_and_start_test_flights(self):
        created = self.make(self.task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        before = ContestUsageLedger.objects.count()
        for item in created["flights"]:
            contestant = Contestant.objects.get(pk=item["contestant_id"])
            assert_can_start_contestant(contestant)
            ContestantTrack.objects.get(contestant=contestant).set_calculator_started()
        self.assertEqual(ContestUsageLedger.objects.count(), before, "no place and no token taken")
        self.assertEqual(resolve_contest_access(self.contest).contestants_used, 1)

    def test_test_flights_do_not_use_up_the_limit_for_a_real_contestant(self):
        ContestUsageLedger.objects.all().delete()
        self.real.delete()
        created = self.make(self.task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        for item in created["flights"]:
            ContestantTrack.objects.get(contestant_id=item["contestant_id"]).set_calculator_started()
        # Both test pilots have started and the limit of one pilot is still free
        self.assertEqual(ContestUsageLedger.objects.count(), 0)
        self.assertEqual(resolve_contest_access(self.contest).contestants_used, 0)
        guest = self.real_contestant_for(self.other_team())
        assert_can_start_contestant(guest)
        _assert_can_reserve_task_slot(
            self.task.navigation_task, guest.team, resolve_contest_access(self.contest), current_contestant=guest
        )
        ContestantTrack.objects.get(contestant=guest).set_calculator_started()
        self.assertEqual(resolve_contest_access(self.contest).contestants_used, 1)

    def test_the_usage_backfill_does_not_count_a_started_test_flight(self):
        ContestUsageLedger.objects.all().delete()
        created = self.make(self.task, perfect=True, with_errors=False)
        ContestantTrack.objects.filter(contestant_id=created["flights"][0]["contestant_id"]).update(
            calculator_started=True
        )
        self.assertEqual(resolve_contest_access(self.contest).contestants_used, 0)

    def test_a_registered_test_flight_does_not_reserve_a_place_in_the_task(self):
        ContestUsageLedger.objects.all().delete()
        self.real.delete()
        self.make(self.task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        guest_team = self.other_team()
        # With the limit of one pilot, two test pilots registered in the task do not block a real one
        _assert_can_reserve_task_slot(self.task.navigation_task, guest_team, resolve_contest_access(self.contest))

    def test_the_contest_page_counts_only_the_real_contestants(self):
        from display.serialisers import NavigationTasksLightSerialiser

        self.make(self.task, perfect=True, with_errors=False)
        data = NavigationTasksLightSerialiser(self.task.navigation_task).data
        self.assertEqual(data["contestant_count"], 1)

    def test_the_guest_capacity_status_counts_only_the_real_contestants(self):
        from types import SimpleNamespace

        from display.serialisers import NavigationTaskNestedTeamRouteSerialiser

        self.make(self.task, perfect=True, with_errors=True, errors=[{"key": "missed_gate", "gate": "TP1"}])
        context = {"request": SimpleNamespace(user=self.contest.created_by)}
        data = NavigationTaskNestedTeamRouteSerialiser(self.task.navigation_task, context=context).data
        self.assertEqual(data["guest_capacity_status"]["guest_created_contestants"], 1)


# ---------------------------------------------------------------------------------------------------------------------
# The REST action
# ---------------------------------------------------------------------------------------------------------------------


class ApiTest(Queued, APITestCase):
    def setUp(self):
        super().setUp()
        self.task = build_precision()
        self.contest = self.task.contest
        self.url = reverse(
            "navigationtasks-test-flights", kwargs={"contest_pk": self.contest.pk, "pk": self.task.navigation_task.pk}
        )
        User = get_user_model()
        self.organiser = User.objects.create(email="test-flights-organiser@example.com")
        assign_perm("view_contest", self.organiser, self.contest)
        assign_perm("change_contest", self.organiser, self.contest)
        self.viewer = User.objects.create(email="test-flights-viewer@example.com")
        assign_perm("view_contest", self.viewer, self.contest)
        self.stranger = User.objects.create(email="test-flights-stranger@example.com")

    def test_nobody_without_the_right_to_change_the_contest_may_use_it(self):
        body = {"perfect": True}
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
        self.assertIn(self.client.post(self.url, body, format="json").status_code, (401, 403))
        self.assertIn(self.client.delete(self.url).status_code, (401, 403))
        for user in (self.viewer, self.stranger):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403, user.email)
            self.assertEqual(self.client.post(self.url, body, format="json").status_code, 403, user.email)
            self.assertEqual(self.client.delete(self.url).status_code, 403, user.email)
        self.assertFalse(contestants_of_test_flights(self.task).exists())

    def test_get_lists_the_errors_the_gates_the_defaults_and_the_flights(self):
        self.client.force_login(self.organiser)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["family"], "gate_timed")
        self.assertEqual([error["key"] for error in data["errors"]], ["time_offset", "missed_gate", "wide_of_gate"])
        self.assertEqual(data["gates"]["timed"], ["SP", "TP1", "TP2", "FP"])
        self.assertEqual(data["defaults"]["air_speed"], 70)
        self.assertIsNotNone(data["defaults"]["start_time"])
        self.assertEqual(data["flights"], [])

    def test_the_default_start_time_is_the_one_a_post_would_use(self):
        self.client.force_login(self.organiser)
        navigation_task = self.task.navigation_task
        # The clock is held still across the two requests: a minute boundary between them would give different starts
        now = datetime.datetime.now(datetime.timezone.utc)
        with patch("display.services.test_flights._now", return_value=now):
            # The task starts now: too recent to be scored, so the default is in the past and says why
            data = self.client.get(self.url).json()
            start = datetime.datetime.fromisoformat(data["defaults"]["start_time"])
            self.assertLessEqual(start, now - datetime.timedelta(hours=3))
            self.assertIn("scheduled for the time shown", data["defaults"]["start_time_note"])
            created = self.client.post(self.url, {"perfect": True}, format="json").json()
            self.assertEqual(datetime.datetime.fromisoformat(created["start_time"]), start)
        # A task in the past is used as it is
        navigation_task.start_time = START
        navigation_task.save()
        data = self.client.get(self.url).json()
        self.assertEqual(datetime.datetime.fromisoformat(data["defaults"]["start_time"]), START)
        self.assertIsNone(data["defaults"]["start_time_note"])

    def test_post_makes_the_flights_and_delete_removes_them(self):
        self.client.force_login(self.organiser)
        body = {
            "perfect": True,
            "with_errors": True,
            "errors": [{"key": "time_offset", "gate": "TP1", "seconds": 30}],
            "start_time": "2020-08-01T08:11:00Z",
            "air_speed": 65,
            "seed": 12,
        }
        response = self.client.post(self.url, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual((data["seed"], data["air_speed"]), (12, 65))
        self.assertEqual([flight["kind"] for flight in data["flights"]], ["perfect", "errors"])
        self.assertEqual([item["state"] for item in data["status"]], ["queued", "queued"])
        self.assertEqual(self.queue.call_count, 2)
        self.assertEqual(contestants_of_test_flights(self.task).count(), 2)
        self.assertEqual(len(self.client.get(self.url).json()["flights"]), 2)

        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"deleted": 2})
        self.assertFalse(contestants_of_test_flights(self.task).exists())

    def test_an_offset_that_cannot_fit_is_a_400_in_words_and_leaves_nothing(self):
        self.client.force_login(self.organiser)
        response = self.client.post(
            self.url,
            {"perfect": True, "with_errors": True, "errors": [{"key": "time_offset", "gate": "TP1", "seconds": 4000}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        detail = response.json()["detail"]
        self.assertIn("TP1 cannot be 4000 s late: the next timed point, TP2, is only", detail)
        self.assertIn("Choose less than", detail)
        self.assertNotIn("Deviations do not fit", detail)
        self.assertFalse(contestants_of_test_flights(self.task).exists())

    def test_a_request_that_is_not_valid_is_a_400_with_the_message(self):
        self.client.force_login(self.organiser)
        response = self.client.post(self.url, {"perfect": False, "with_errors": False}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Choose at least one flight", response.json()["detail"])
        response = self.client.post(
            self.url,
            {"with_errors": True, "errors": [{"key": "missed_gate", "gate": "NOPE"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("'NOPE' is not a valid gate", response.json()["detail"])
        response = self.client.post(self.url, {"perfect": True, "air_speed": "x"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_the_contestant_serialisers_say_which_are_test_flights(self):
        self.client.force_login(self.organiser)
        self.client.post(self.url, {"perfect": True, "start_time": "2020-08-01T08:11:00Z"}, format="json")
        url = reverse(
            "contestants-list",
            kwargs={"contest_pk": self.contest.pk, "navigationtask_pk": self.task.navigation_task.pk},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        flags = {item["contestant_number"]: item["is_test_flight"] for item in response.json()}
        self.assertEqual(sorted(flags.values()), [False, True])
        # Read-only: nobody can mark (or unmark) a contestant through the API
        test_pk = contestants_of_test_flights(self.task).get().pk
        real_pk = self.task.contestant.pk
        detail = reverse(
            "contestants-detail",
            kwargs={"contest_pk": self.contest.pk, "navigationtask_pk": self.task.navigation_task.pk, "pk": real_pk},
        )
        self.client.patch(detail, {"is_test_flight": True}, format="json")
        self.assertFalse(Contestant.objects.get(pk=real_pk).is_test_flight)
        self.assertTrue(Contestant.objects.get(pk=test_pk).is_test_flight)

    def test_the_live_map_message_carries_the_flag(self):
        from websocket_channels import serialize_contestant

        created = self.make(self.task, perfect=True, with_errors=False)
        contestant = Contestant.objects.get(pk=created["flights"][0]["contestant_id"])
        self.assertTrue(serialize_contestant(contestant)["is_test_flight"])
        self.assertFalse(serialize_contestant(Contestant.objects.get(pk=self.task.contestant.pk))["is_test_flight"])

    def make(self, task, **arguments):
        arguments.setdefault("start_time", START)
        return test_flights.create_test_flights(task.navigation_task, **arguments)


# ---------------------------------------------------------------------------------------------------------------------
# A Traccar that cannot be reached or refuses the login
# ---------------------------------------------------------------------------------------------------------------------

TRACCAR_DOWN = Exception("Failed authenticating session: Invalid credentials")


class _DownTraccar:
    """A Traccar whose every call fails with the error of a refused login (the client authenticates on first use)."""

    def __init__(self):
        self.calls = []  # (method, args) of every attempt

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            self.calls.append((name, args))
            raise TRACCAR_DOWN

        return fail


class TraccarDown(Scoring):
    """go_down() replaces the mock by a Traccar that fails on every call. Called after the task is built, as the
    organiser's contest exists before Traccar goes away."""

    def go_down(self):
        self.down = _DownTraccar()
        for target in TRACCAR_TARGETS:
            patcher = patch(target, return_value=self.down)
            patcher.start()
            self.addCleanup(patcher.stop)


class TraccarDownTest(TraccarDown, TransactionTestCase):
    def test_the_flights_are_made_and_scored_without_traccar(self):
        task = build_precision()
        self.go_down()
        created = self.make(task, perfect=True, with_errors=True, errors=[{"key": "time_offset", "gate": "TP1", "seconds": 60}])
        self.assertEqual([item["state"] for item in test_flights.test_flights_status(task.navigation_task)], ["scored", "scored"])
        self.assertEqual(len(created["flights"]), 2)
        for person in pilots_of_test_flights(task.contest):
            self.assertTrue(person.app_tracking_id and person.simulator_tracking_id)

    def test_removing_never_fails_because_of_traccar(self):
        task = build_precision()
        self.go_down()
        self.make(task, perfect=True, with_errors=False)
        self.assertEqual(test_flights.remove_test_flights(task.navigation_task), 1)
        self.assertFalse(contestants_of_test_flights(task).exists())
        self.assertFalse(pilots_of_test_flights(task.contest).exists())

    def test_removing_flights_made_when_traccar_worked_is_best_effort(self):
        # Test pilots made before the devices were left out have devices: the removal still goes through
        task = build_precision()
        self.make(task, perfect=True, with_errors=False)
        self.go_down()
        with patch("display.services.test_flights._delete_traccar_devices", wraps=test_flights._delete_traccar_devices) as delete:
            test_flights.remove_test_flights(task.navigation_task)
        delete.assert_called()
        self.assertFalse(contestants_of_test_flights(task).exists())

    def test_a_real_person_and_contestant_still_attempt_traccar_but_are_saved_during_an_outage(self):
        # Unlike a test flight's pilot, a real person and a real hardware-tracker contestant still go to Traccar; with
        # it down they are saved anyway, the attempt is made, and the person is marked for a later registration.
        task = build_precision()
        self.go_down()
        person = Person.objects.create(first_name="Real", last_name="Pilot", email="real.pilot@example.com")
        self.assertFalse(person.traccar_devices_registered)
        attempted = [args[1] for name, args in self.down.calls if name == "get_or_create_device"]
        self.assertIn(person.app_tracking_id, attempted)
        self.down.calls.clear()
        real = Contestant.objects.get(pk=task.contestant.pk)
        real.tracking_service = "traccar"
        real.tracking_device = "device"
        real.tracker_device_id = "real-hardware-1"
        real.save()
        self.assertEqual(Contestant.objects.get(pk=real.pk).tracker_device_id, "real-hardware-1")
        attempted = [args[1] for name, args in self.down.calls if name == "get_or_create_device"]
        self.assertIn("real-hardware-1", attempted)

    def test_a_test_flight_person_makes_no_call_to_traccar_and_keeps_the_mark(self):
        self.go_down()
        person = Person.objects.create(first_name="Test", last_name="Pilot", email="someone@test-flight.invalid")
        self.assertTrue(person.traccar_devices_registered)
        self.assertEqual(self.down.calls, [])

    def test_a_failed_import_is_told_from_a_queued_one(self):
        task = build_precision()
        self.go_down()
        with patch.object(import_gpx_track, "apply_async", MagicMock()):
            created = self.make(task, perfect=True, with_errors=False)
        (flight,) = created["flights"]
        self.assertEqual(test_flights.test_flights_status(task.navigation_task)[0]["state"], "queued")
        with patch("playback_tools.playback.insert_gpx_file", side_effect=RuntimeError("the calculator broke")):
            import_gpx_track(flight["contestant_id"], "<gpx/>")
        (status,) = test_flights.test_flights_status(task.navigation_task)
        self.assertEqual(status["state"], "failed")
        self.assertIn("the calculator broke", status["failure"])
        self.assertIn("Make it again", status["failure"])
        # A new attempt that works clears it
        with patch("playback_tools.playback.insert_gpx_file"):
            import_gpx_track(flight["contestant_id"], "<gpx/>")
        self.assertNotEqual(test_flights.test_flights_status(task.navigation_task)[0]["state"], "failed")

    def test_a_track_that_cannot_be_read_or_has_no_positions_is_failed_and_not_queued(self):
        task = build_precision()
        self.go_down()
        with patch.object(import_gpx_track, "apply_async", MagicMock()):
            created = self.make(task, perfect=True, with_errors=False)
        (flight,) = created["flights"]
        for text, message in (
            ("this is not a GPX file", "could not be read"),
            (test_flights.positions_to_gpx([]), "no position with a time"),
        ):
            with self.subTest(message=message):
                import_gpx_track(flight["contestant_id"], text)  # the task logs and records, it does not raise
                (status,) = test_flights.test_flights_status(task.navigation_task)
                self.assertEqual(status["state"], "failed")
                self.assertIn(message, status["failure"])


class QueueDownTest(Queued, APITestCase):
    def setUp(self):
        super().setUp()
        self.task = build_precision()
        self.url = reverse(
            "navigationtasks-test-flights",
            kwargs={"contest_pk": self.task.contest.pk, "pk": self.task.navigation_task.pk},
        )
        organiser = get_user_model().objects.create(email="queue-down-organiser@example.com")
        assign_perm("view_contest", organiser, self.task.contest)
        assign_perm("change_contest", organiser, self.task.contest)
        self.client.force_login(organiser)

    def test_a_job_queue_that_cannot_be_reached_is_a_503_with_a_sentence_and_the_status_says_failed(self):
        self.queue.side_effect = ConnectionError("Error 111 connecting to redis:6379")
        response = self.client.post(self.url, {"perfect": True, "seed": 4}, format="json")
        self.assertEqual(response.status_code, 503, response.content)
        self.assertIn("could not be queued for scoring", response.json()["detail"])
        (flight,) = self.client.get(self.url).json()["flights"]
        self.assertEqual(flight["state"], "failed")
        self.assertIn("could not be queued", flight["failure"])

    def test_the_api_works_with_a_traccar_that_refuses_the_login(self):
        for target in TRACCAR_TARGETS:
            patcher = patch(target, return_value=_DownTraccar())
            patcher.start()
            self.addCleanup(patcher.stop)
        response = self.client.post(self.url, {"perfect": True, "seed": 4}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client.delete(self.url).json(), {"deleted": 1})
