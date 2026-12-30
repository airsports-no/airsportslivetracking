"""Scenario tests: synthetic flights through the real calculators for CIMA 2.A6 and 2.B2 (turnpoint hunts).

The catalogue: typically 100 points per photo (turn point identified), 200 per time gate, and for 2.A6 a bonus for the
full and correct sequence; a timing gate more than 10 s from its prediction costs 10 points per second beyond the
tolerance, time over the maximum task duration 10 points per second, a photo wrongly identified 50% of its value, a
quarantine breach 100%. P = 1000 x Q / Qmax, Qmax the best Q of the task. 2.B2 flies the same hunt on limited fuel and
has no sequence: every crossing scores in whatever order the pilot flies.

The route has no backbone: three standalone timed points CP1, CP2, CP3 on a line east, and two free targets worth 100
each. The pilot declares the times of the three timed points (174 s apart) and the sequence. The end of the task, for the
maximum duration, is the last gate crossed (the application has no other event for it).

Tests marked xfail(strict=True) are known disagreements of the application, with the finding and the slice of
docs/PLAN_task_scoring_reliability.md that will fix them.
"""

import datetime


from display.calculators.tests import catalogue_oracle as oracle
from display.calculators.tests.cima_scenario_support import CimaScenarioCase, first_crossing_errors
from display.calculators.tests.flight_simulator import (
    LateralOffset,
    Reverse,
    SkipGate,
    TimeOffset,
    add_contestant,
    build_task,
    gate_crossings,
    generate_track,
    hunt_route_geojson,
)
from display.utilities.task_types import LIMITED_FUEL_TURNPOINT_HUNT, TURNPOINT_HUNT

START = datetime.datetime(2020, 8, 1, 8, 15, tzinfo=datetime.timezone.utc)
COMPULSORY = {"CP1": (0, 0), "CP2": (6000, 0), "CP3": (12000, 0)}
TARGETS = {"A": (3000, -1500, 100), "B": (9000, 1500, 100)}
TIMED = ["CP1", "CP2", "CP3"]
SEQUENCE = ["CP1", "A", "CP2", "B", "CP3"]
SEQUENCE_BONUS = 250
# A late CP2 re-times the target before it (A moves 12.5 s, to 99.5 s: the instant of a sample, which are half a second
# off the whole seconds), so that the track has a sample exactly on the turn at A, which touches the gate line without
# crossing it. Samples a quarter of a second off the whole seconds keep clear of every re-timed point of these routes.
SAMPLE_OFFSET_S = 0.25
MAX_DURATION_MINUTES = 15  # from take-off at 08:05: the deadline is 08:20:00, CP3 is crossed at 08:20:48


def declaration(sequence=SEQUENCE, seconds=(0, 174, 348), **extra):
    times = {name: START + datetime.timedelta(seconds=offset) for name, offset in zip(TIMED, seconds)}
    payload = {"compulsory_point_times": {name: time.isoformat() for name, time in times.items()}, **extra}
    if sequence:
        payload["declared_sequence"] = sequence
    return payload


def configure(bonus=SEQUENCE_BONUS, maximum_duration=None):
    def configure_scorecard(scorecard):
        scorecard.turnpoint_hunt_sequence_bonus = bonus
        if maximum_duration:
            scorecard.maximum_task_duration_minutes = maximum_duration

    return configure_scorecard


def build(subtype, declared=None, bonus=SEQUENCE_BONUS, maximum_duration=None, targets=TARGETS, **options):
    task = build_task(
        hunt_route_geojson(compulsory=COMPULSORY, catalogue=targets),
        task_subtype=subtype,
        scorecard_shortcut="CIMA Precision",
        configure_scorecard=configure(bonus, maximum_duration),
        whole_second_gate_times=True,
        **options,
    )
    return task.declare(declared if declared is not None else declaration())


def flown_times(order):
    """Expected times of the points of a flight over `order`: the timed points as declared, the free targets half way
    between their timed neighbours."""
    times = {name: START + datetime.timedelta(seconds=offset) for name, offset in zip(TIMED, (0, 174, 348))}
    times.update({"A": START + datetime.timedelta(seconds=87), "B": START + datetime.timedelta(seconds=261)})
    return {name: times[name] for name in order}


def hunt_quality(task, track, declared_sequence, *, targets=TARGETS, maximum_duration_minutes=None, order=None):
    """Q of a flown hunt, from the geometry: the targets overflown, the timing errors of the three timed points, the
    full sequence, and the seconds the last gate was crossed after the deadline. With `order` the gate lines are those
    of a flight over the points in that order (whatever sequence was declared)."""
    if order:
        by_name = {w.name: w for w in task.effective_waypoints}
        crossings = gate_crossings([by_name[name] for name in order], flown_times(order), track, task.projector)
    else:
        crossings = task.crossings(track, [*TIMED, *targets])
    photo_values = [targets[name][2] for name in targets if crossings[name]]
    errors = first_crossing_errors(crossings, TIMED)
    flown_order = [
        name for _, name in sorted((crossings[name][0].time, name) for name in [*TIMED, *targets] if crossings[name])
    ]
    full_sequence = bool(declared_sequence) and flown_order == declared_sequence
    over = 0.0
    if maximum_duration_minutes:
        deadline = task.contestant.takeoff_time + datetime.timedelta(minutes=maximum_duration_minutes)
        last = max((crossings[name][-1].time for name in [*TIMED, *targets] if crossings[name]), default=deadline)
        over = max(0.0, (last - deadline).total_seconds())
    return photo_values, errors, full_sequence, over


PERFECT_2A6 = oracle.q_turnpoint_hunt([100, 100], [0, 0, 0], sequence_bonus=SEQUENCE_BONUS, full_sequence=True)
PERFECT_2B2 = oracle.q_limited_fuel_turnpoint_hunt([100, 100], [0, 0, 0])


class TurnpointHuntFlightsTest(CimaScenarioCase):
    def build(self, **options):
        self.task = build(TURNPOINT_HUNT, **options)
        self.assertTrue(self.task.contestant.contestanttaskconfiguration.is_valid)
        return self.task

    def fly(self, *deviations, maximum_duration=None, reference_declared=None, **options):
        self.fly_reference_pilot(declared=reference_declared)
        track = self.task.generate_track(list(deviations), **options)
        result = self.task.run(track)
        photos, errors, full, over = hunt_quality(self.task, track, SEQUENCE, maximum_duration_minutes=maximum_duration)
        q = oracle.q_turnpoint_hunt(
            photos, errors, sequence_bonus=SEQUENCE_BONUS, full_sequence=full, seconds_over_maximum_duration=over
        )
        return result, self.final_against_reference(q, PERFECT_2A6)

    def test_the_time_gates_are_the_declared_times(self):
        task = self.build()
        self.assertEqual(task.gate_times["CP1"], START)
        self.assertEqual(task.gate_times["CP3"] - task.gate_times["CP1"], datetime.timedelta(seconds=348))
        self.assertEqual([w.name for w in task.effective_waypoints], SEQUENCE)

    def test_perfect_flight_scores_the_task_value(self):
        self.build()
        result, expected = self.fly()
        self.assertEqual(expected, 1000)
        self.assert_final_score(result, expected, "perfect flight")

    def test_a_timing_gate_eight_seconds_off_is_inside_the_tolerance_and_costs_nothing(self):
        self.build()
        result, expected = self.fly(TimeOffset("CP2", 8))
        self.assertEqual(expected, 1000)
        self.assert_final_score(result, expected, "CP2 8 s late")

    def test_a_timing_gate_twenty_five_seconds_off_costs_ten_points_per_second_beyond_the_tolerance(self):
        self.build()
        result, expected = self.fly(TimeOffset("CP2", 25), sample_offset_s=SAMPLE_OFFSET_S)
        self.assertEqual(expected, oracle.round_half_up(1000 * (1050 - 150) / 1050))
        self.assert_final_score(result, expected, "CP2 25 s late")

    def test_a_target_missed_loses_its_points_and_the_sequence_bonus(self):
        self.build()
        result, expected = self.fly(SkipGate("B"))
        self.assertEqual(expected, oracle.round_half_up(1000 * (100 + 600) / 1050))
        self.assert_final_score(result, expected, "B missed")

    def test_time_over_the_maximum_duration_costs_ten_points_per_second(self):
        self.build(maximum_duration=MAX_DURATION_MINUTES)
        # The reference pilot who sets Qmax declares one minute earlier, so CP3 is crossed at 08:19:48, inside the
        # maximum duration (deadline 08:20:00), and flies a perfect Q of 1050; the pilot under test is 48 s over.
        early = declaration(seconds=(-60, 114, 288))
        result, expected = self.fly(maximum_duration=MAX_DURATION_MINUTES, reference_declared=early)
        self.assertEqual(expected, oracle.round_half_up(1000 * (1050 - 480) / 1050))
        self.assert_final_score(result, expected, "CP3 48 s after the maximum duration")

    def test_the_time_over_the_maximum_duration_costs_ten_points_per_second_of_q(self):
        """The raw quality of the over-duration flight: the catalogue's Q, whatever the best pilot of the task flew."""
        self.build(maximum_duration=MAX_DURATION_MINUTES)
        result = self.task.run(self.task.generate_track([]))
        self.assertEqual(result.raw_quality, PERFECT_2A6 - 480)
        over = result.messages_of_type("turnpoint_hunt_maximum_duration_exceeded")
        self.assertEqual([(m.gate.name, m.kind, m.score) for m in over], [("CP3", "penalty", 480.0)])

    def test_backtracking_is_not_penalised(self):
        """The catalogue has no backtracking penalty for the hunts (2.A1-2.A5 have 50%)."""
        self.build()
        track = self.task.generate_track([Reverse("CP1", seconds=12, fraction=0.5)])
        result = self.task.run(track)
        self.assertEqual(result.messages_of_type("backtracking"), [])
        self.assertEqual(result.raw_quality, PERFECT_2A6)

    def test_two_pilots_in_the_same_task_are_scored_against_the_best(self):
        self.build()
        second = add_contestant(self.task).declare(declaration())
        track_a = self.task.generate_track([TimeOffset("CP3", 12)])
        track_b = second.generate_track([SkipGate("A"), TimeOffset("CP2", 25)])
        a, b = self.task.run(track_a), second.run(track_b)
        qs = []
        for task, track in ((self.task, track_a), (second, track_b)):
            photos, errors, full, _ = hunt_quality(task, track, SEQUENCE)
            qs.append(oracle.q_turnpoint_hunt(photos, errors, sequence_bonus=SEQUENCE_BONUS, full_sequence=full))
        expected = oracle.final_scores(qs)
        self.assertEqual(expected[0], 1000)
        self.assertLess(expected[1], 1000)
        self.assertEqual((a.score, b.score), tuple(expected))


class LimitedFuelTurnpointHuntFlightsTest(CimaScenarioCase):
    """2.B2: every crossing scores, in any order; no sequence bonus."""

    def build(self, sequence=SEQUENCE, **options):
        self.task = build(
            LIMITED_FUEL_TURNPOINT_HUNT,
            declared=declaration(sequence, fuel_metadata={"declared_endurance_minutes": 90}),
            bonus=0,
            **options,
        )
        self.assertTrue(self.task.contestant.contestanttaskconfiguration.is_valid)
        return self.task

    def expected(self, track, order=None):
        photos, errors, _, _ = hunt_quality(self.task, track, [], order=order)
        return self.final_against_reference(oracle.q_limited_fuel_turnpoint_hunt(photos, errors), PERFECT_2B2)

    def fly(self, *deviations, **options):
        self.fly_reference_pilot()
        track = self.task.generate_track(list(deviations), **options)
        return self.task.run(track), self.expected(track)

    def flown_in_order(self, names):
        """A track over the points in `names` in that order, timed as the declaration times the timed points (the free
        targets half way between their neighbours), whatever the declared sequence is."""
        by_name = {w.name: w for w in self.task.effective_waypoints}
        return generate_track([by_name[name] for name in names], flown_times(names), projector=self.task.projector)

    def test_perfect_flight_scores_the_task_value(self):
        self.build()
        result, expected = self.fly()
        self.assertEqual(expected, 1000)
        self.assert_final_score(result, expected, "perfect flight")

    def test_a_timing_gate_twenty_five_seconds_off(self):
        self.build()
        result, expected = self.fly(TimeOffset("CP2", 25), sample_offset_s=SAMPLE_OFFSET_S)
        self.assertEqual(expected, oracle.round_half_up(1000 * (800 - 150) / 800))
        self.assert_final_score(result, expected, "CP2 25 s late")

    def test_targets_flown_in_an_order_different_from_the_declaration_all_score(self):
        self.build(sequence=["CP1", "B", "CP2", "A", "CP3"])
        order = ["CP1", "A", "CP2", "B", "CP3"]
        track = self.flown_in_order(order)
        result = self.task.run(track)
        expected = self.expected(track, order)
        self.assertEqual(expected, 1000)
        self.assert_final_score(result, expected, "A and B flown the other way round")

    def test_no_declared_sequence_at_all(self):
        self.build(sequence=None)
        order = ["CP1", "A", "CP2", "B", "CP3"]
        track = self.flown_in_order(order)
        result = self.task.run(track)
        expected = self.expected(track, order)
        self.assertEqual(expected, 1000)
        self.assert_final_score(result, expected, "no declared sequence")

    def test_a_target_not_flown_costs_nothing_but_its_value(self):
        self.build()
        result, expected = self.fly(SkipGate("A"))
        self.assertEqual(result.raw_quality, oracle.q_limited_fuel_turnpoint_hunt([100], [0, 0, 0]))
        self.assertEqual(result.messages_of_type("gate_score"), [m for m in result.messages_of_type("gate_score") if not m.score])
        self.assert_final_score(result, expected, "A missed")

    def test_a_timed_point_not_flown_earns_and_costs_nothing(self):
        self.build()
        result = self.task.run(self.task.generate_track([LateralOffset("CP3", 3000)]))
        self.assertEqual(result.raw_quality, oracle.q_limited_fuel_turnpoint_hunt([100, 100], [0, 0, None]))

    def test_every_gate_is_charged_once_and_scores_in_raw_points(self):
        self.build()
        result = self.task.run(self.task.generate_track([TimeOffset("CP2", 25)]))
        scored = [(m.gate.name, m.score_type, m.kind, m.score) for m in result.messages if m.score]
        self.assertEqual(
            scored,
            [
                ("CP1", "turnpoint_hunt_time_gate_value", "achievement", 200.0),
                ("A", "turnpoint_hunt_target_value", "achievement", 100.0),
                ("CP2", "turnpoint_hunt_time_gate_value", "achievement", 200.0),
                ("CP2", "turnpoint_hunt_compulsory_timing", "penalty", 150.0),
                ("B", "turnpoint_hunt_target_value", "achievement", 100.0),
                ("CP3", "turnpoint_hunt_time_gate_value", "achievement", 200.0),
            ],
        )

    def test_backtracking_is_not_penalised(self):
        self.build()
        result = self.task.run(self.task.generate_track([Reverse("CP1", seconds=12, fraction=0.5)]))
        self.assertEqual(result.messages_of_type("backtracking"), [])
        self.assertEqual(result.raw_quality, PERFECT_2B2)

    def test_a_target_the_declared_sequence_leaves_out_still_scores(self):
        self.build(sequence=["CP1", "A", "CP2", "CP3"])
        order = ["CP1", "A", "CP2", "B", "CP3"]
        track = self.flown_in_order(order)
        result = self.task.run(track)
        self.assertEqual(result.raw_quality, PERFECT_2B2)

    def test_a_target_whose_gate_line_lies_along_the_track_scores_without_a_declared_sequence(self):
        """Without a declared sequence the effective route is the timed points in time order with the targets after
        them, and the compiled gate line of a target is laid by that list: T's is square to CP3 -> T. The pilot flies
        CP1, CP2, T, CP3 and turns at T, so the track touches that line at T and never crosses it (finding of the 2.B2
        tutorial, 2026-12-28: TP 1 never scored for any pilot). A free-order gate is flown when the track passes
        within its half width of the point, from any direction, so T scores."""
        self.build(sequence=None, targets={"T": (11000, 3000, 100)})
        by_name = {w.name: w for w in self.task.effective_waypoints}
        self.assertEqual(list(by_name), ["CP1", "CP2", "CP3", "T"])
        order = ["CP1", "CP2", "T", "CP3"]
        times = {name: START + datetime.timedelta(seconds=offset) for name, offset in zip(order, (0, 174, 287, 348))}
        track = generate_track([by_name[name] for name in order], times, projector=self.task.projector)
        self.assertEqual(self.task.crossings(track, ["T"])["T"], [], "the compiled gate line of T is never crossed")
        result = self.task.run(track)
        self.assertEqual(result.raw_quality, oracle.q_limited_fuel_turnpoint_hunt([100], [0, 0, 0]))
