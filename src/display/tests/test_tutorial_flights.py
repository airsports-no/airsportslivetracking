"""The tutorial_flights command (display.services.tutorial_flights): fictional pilots with scored flights for a task that exists.

TransactionTestCase: the score of a flight is written by a thread of the calculator that must see committed data. The flights
are scored by the real calculators in this process (as the command does), two pilots at most to keep the file quick.
"""

import datetime
import io
import json

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from guardian.shortcuts import assign_perm

from display.calculators.tests.flight_simulator import (
    add_contestant,
    build_task,
    curve_with_hidden_gates_route_geojson,
    precision_route_geojson,
)
from display.calculators.tests.test_synthetic_flight_tool import build_contract, build_duration, build_hunt
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestantReceivedPosition,
    ContestantTrack,
    Crew,
    MyUser,
    NavigationTask,
    Person,
    Team,
)
from display.tests.test_test_flights import build_circle, build_poker
from display.services.tutorial_flights import FlightsError, fly_existing_contestant
from display.utilities.task_types import TURNPOINT_HUNT, UNKNOWN_LEGS

PILOT_EMAIL_START = "tutorial-pilot-"
LEGS = ((120.0, 5000.0), (50.0, 5000.0), (335.0, 5000.0), (60.0, 5000.0))


def run(*arguments, owner="owner@example.com", **options):
    out = io.StringIO()
    call_command("tutorial_flights", *arguments, owner=owner, stdout=out, **options)
    return out.getvalue()


def run_json(task, **options):
    options.setdefault("flights", 2)
    return json.loads(run(task=task.name, contest=task.contest.name, json=True, **options))


def unknown_legs_task(name: str):
    """A 2.A5 task made the way the tests of the scoring make one: two unknown-leg points with an extension each, and hidden
    gates, on a route of SP, four turn points and FP."""
    route = precision_route_geojson(
        legs=LEGS + ((130.0, 5000.0),),
        hidden_gates={1: (0.5,), 3: (0.5,)},
        unknown_legs={"TP1": [(150.0, 3500.0)], "TP3": [(300.0, 3500.0)]},
    )
    return build_task(route, task_subtype=UNKNOWN_LEGS, scorecard_shortcut="CIMA Precision", name=name)


def own_persons():
    return Person.objects.filter(email__startswith=PILOT_EMAIL_START)


@override_settings(DEBUG=True)
class TutorialFlights(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.owner = MyUser.objects.create(email="owner@example.com")

    def manage(self, task):
        assign_perm("display.change_contest", self.owner, task.contest)

    def test_a_2a5_task_gets_pilots_with_scored_flights_and_running_again_replaces_only_them(self):
        simulated = unknown_legs_task("Unknown legs task")
        self.manage(simulated)
        task = simulated.navigation_task
        bystander = Person.objects.create(first_name="Real", last_name="Pilot", email="real.pilot@example.com")
        seeds_pilot = Person.objects.create(
            first_name="Demo", last_name="Pilot", email=f"demo-pilot-{self.owner.pk}-01@demo.invalid"
        )
        first = run_json(task)
        with self.subTest("what the JSON says"):
            self.assertEqual(first["task"], {"id": task.pk, "name": "Unknown legs task"})
            self.assertEqual(first["contest"]["id"], task.contest_id)
            self.assertEqual(first["live_map_path"], f"/competition-map/{task.contest_id}/{task.pk}")
            self.assertEqual(first["replay_path"], first["live_map_path"] + "?mode=playback&autoplay=true")
            self.assertEqual(len(first["contestants"]), 2)
            self.assertEqual([item["number"] for item in first["contestants"]], [2, 3])  # after the pilot of the task
            for item in first["contestants"]:
                self.assertIn(
                    f"/navigationtask/{task.pk}/downloadflightorders/?contestant_pks={item['id']}",
                    item["flight_order_path"],
                )
        with self.subTest("the flights are generated and scored, in the past"):
            for item in first["contestants"]:
                contestant = Contestant.objects.get(pk=item["id"])
                self.assertTrue(ContestantTrack.objects.get(contestant=contestant).calculator_finished)
                self.assertTrue(ContestantReceivedPosition.objects.filter(contestant=contestant).exists())
                self.assertIsNotNone(item["score"])
                self.assertEqual(contestant.contestanttaskconfiguration.is_valid, True)
                self.assertLess(
                    contestant.finished_by_time.timestamp(), datetime.datetime.now(datetime.timezone.utc).timestamp()
                )
        with self.subTest("the errors go on the gates the route has"):
            gates = {"SP", "TP1", "TP2", "TP3", "TP4", "FP", "HG1", "HG2"}
            for item in first["contestants"]:
                for deviation in item["deviations"]:
                    self.assertIn(deviation.split(" ")[0], gates)
        with self.subTest("the pilots are the command's, and the others are not touched"):
            self.assertEqual(own_persons().count(), 2)
            self.assertTrue(
                all(
                    person.email.startswith(f"{PILOT_EMAIL_START}{self.owner.pk}-{task.pk}-")
                    for person in own_persons()
                )
            )
            self.assertEqual(
                set(Aeroplane.objects.filter(registration__startswith="LN-TP").values_list("registration", flat=True)),
                {f"LN-TP{self.owner.pk}-{task.pk}-1", f"LN-TP{self.owner.pk}-{task.pk}-2"},
            )
            self.assertTrue(Person.objects.filter(pk=bystander.pk).exists())
            self.assertTrue(Person.objects.filter(pk=seeds_pilot.pk).exists())
            pilot_of_the_task = simulated.contestant
            self.assertTrue(Contestant.objects.filter(pk=pilot_of_the_task.pk).exists())
            self.assertFalse(ContestantReceivedPosition.objects.filter(contestant=pilot_of_the_task).exists())
        second = run_json(task)
        with self.subTest("again replaces the pilots it made"):
            self.assertEqual(own_persons().count(), 2)
            self.assertEqual(task.contestant_set.count(), 3)
            self.assertFalse(Contestant.objects.filter(pk__in=[item["id"] for item in first["contestants"]]).exists())
            self.assertEqual([item["number"] for item in second["contestants"]], [2, 3])
            self.assertEqual(Contestant.objects.get(pk=simulated.contestant.pk).navigation_task, task)
            self.assertTrue(Person.objects.filter(pk=bystander.pk).exists())
            self.assertTrue(Person.objects.filter(pk=seeds_pilot.pk).exists())
        with self.subTest("the same seed gives the same flights"):
            self.assertEqual(
                [(item["name"], item["deviations"], item["air_speed_kt"]) for item in first["contestants"]],
                [(item["name"], item["deviations"], item["air_speed_kt"]) for item in second["contestants"]],
            )
        with self.subTest(
            "the pilots of a deleted task are removed by the next run, and --remove removes only the task's"
        ):
            other = unknown_legs_task("Another unknown legs task")
            self.manage(other)
            task.delete()
            self.assertEqual(own_persons().count(), 2)  # nothing deletes persons with a task
            third = run_json(other.navigation_task, flights=1)
            self.assertEqual(len(third["contestants"]), 1)
            self.assertEqual(own_persons().count(), 1)
            self.assertTrue(
                own_persons().get().email.startswith(f"{PILOT_EMAIL_START}{self.owner.pk}-{other.navigation_task.pk}-")
            )
            output = run(task=other.navigation_task.name, contest=other.contest.name, remove=True)
            self.assertIn("Removed", output)
            self.assertEqual(own_persons().count(), 0)
            self.assertEqual(other.navigation_task.contestant_set.count(), 1)
            self.assertTrue(Person.objects.filter(pk=bystander.pk).exists())
            self.assertTrue(Person.objects.filter(pk=seeds_pilot.pk).exists())
            self.assertFalse(Team.objects.filter(aeroplane__registration__startswith="LN-TP").exists())
            self.assertFalse(Crew.objects.filter(member1__email__startswith=PILOT_EMAIL_START).exists())

    def existing_contestant_task(self, name):
        """A task with the pilot build_task makes (take-off in 2020, so its flight is in the past) and a bystander on the same task."""
        simulated = build_task(precision_route_geojson(legs=LEGS, hidden_gates={1: (0.5,)}), name=name)
        self.manage(simulated)
        bystander = add_contestant(simulated, takeoff_time=datetime.datetime(2020, 8, 1, 9, 5, tzinfo=datetime.timezone.utc))
        return simulated, bystander

    def test_an_existing_contestant_flies_at_its_own_times_and_nothing_else_is_made_or_touched(self):
        simulated, bystander = self.existing_contestant_task("Existing contestant task")
        task = simulated.navigation_task
        pilot = simulated.contestant
        times = (pilot.tracker_start_time, pilot.takeoff_time, pilot.finished_by_time, pilot.air_speed)
        before = (Person.objects.count(), Team.objects.count(), Contestant.objects.count(), Aeroplane.objects.count())
        flown = json.loads(
            run(task=task.name, contest=task.contest.name, json=True, contestant=pilot.pk, recipe="typical")
        )
        with self.subTest("the JSON has that contestant, with its flight order path and a score"):
            self.assertEqual([item["id"] for item in flown["contestants"]], [pilot.pk])
            self.assertEqual(flown["task"], {"id": task.pk, "name": task.name})
            self.assertEqual(flown["live_map_path"], f"/competition-map/{task.contest_id}/{task.pk}")
            self.assertEqual(flown["replay_path"], flown["live_map_path"] + "?mode=playback&autoplay=true")
            self.assertIn(
                f"/navigationtask/{task.pk}/downloadflightorders/?contestant_pks={pilot.pk}",
                flown["contestants"][0]["flight_order_path"],
            )
            self.assertEqual(flown["contestants"][0]["role"], "typical")
            self.assertTrue(flown["contestants"][0]["deviations"])
            self.assertIsNotNone(flown["contestants"][0]["score"])
            self.assertEqual(flown["contestants"][0]["air_speed_kt"], pilot.air_speed)
        with self.subTest("the contestant is flown and scored at its own, unchanged times, in the past"):
            pilot.refresh_from_db()
            self.assertEqual((pilot.tracker_start_time, pilot.takeoff_time, pilot.finished_by_time, pilot.air_speed), times)
            self.assertTrue(ContestantTrack.objects.get(contestant=pilot).calculator_finished)
            positions = ContestantReceivedPosition.objects.filter(contestant=pilot).order_by("time")
            self.assertTrue(positions.exists())
            self.assertGreaterEqual(positions.first().time, pilot.tracker_start_time)
            self.assertLess(positions.last().time, datetime.datetime.now(datetime.timezone.utc))
        with self.subTest("nothing is made and nobody else is touched"):
            self.assertEqual(
                (Person.objects.count(), Team.objects.count(), Contestant.objects.count(), Aeroplane.objects.count()), before
            )
            self.assertEqual(own_persons().count(), 0)
            self.assertFalse(ContestantReceivedPosition.objects.filter(contestant=bystander.contestant).exists())
        with self.subTest("again replaces the contestant's own flight"):
            again = json.loads(
                run(task=task.name, contest=task.contest.name, json=True, contestant=pilot.pk, recipe="typical")
            )
            self.assertEqual(again["contestants"][0]["score"], flown["contestants"][0]["score"])
            self.assertEqual(again["contestants"][0]["deviations"], flown["contestants"][0]["deviations"])
            self.assertEqual(ContestantTrack.objects.filter(contestant=pilot).count(), 1)

    def test_the_clean_recipe_gives_an_existing_contestant_a_flight_without_errors(self):
        simulated, _ = self.existing_contestant_task("Clean existing contestant task")
        task = simulated.navigation_task
        flown = json.loads(
            run(task=task.name, contest=task.contest.name, json=True, contestant=simulated.contestant.pk, recipe="clean")
        )
        self.assertEqual(flown["contestants"][0]["deviations"], [])
        self.assertTrue(ContestantTrack.objects.get(contestant=simulated.contestant).calculator_finished)

    def test_an_existing_contestant_whose_flight_is_not_over_is_refused_before_anything_changes(self):
        simulated, _ = self.existing_contestant_task("Ahead of the clock task")
        pilot = simulated.contestant
        # The clock is given (the contestant took off at 08:05 UTC in 2020): the flight must not be made while it is still on
        for now, ends in (
            (datetime.datetime(2020, 8, 1, 8, 20, tzinfo=datetime.timezone.utc), "during the flight"),
            (datetime.datetime(2020, 8, 1, 6, 0, tzinfo=datetime.timezone.utc), "before the take-off"),
        ):
            with self.subTest(ends), self.assertRaisesMessage(FlightsError, "is not over yet"):
                fly_existing_contestant(self.owner, simulated.navigation_task, pilot.pk, seed=1, recipe="typical", now=now)
        self.assertFalse(ContestantReceivedPosition.objects.filter(contestant=pilot).exists())
        self.assertFalse(ContestantTrack.objects.filter(contestant=pilot, calculator_finished=True).exists())
        # Over, by the same clock: it flies
        over = pilot.finished_by_time + datetime.timedelta(minutes=2)
        result = fly_existing_contestant(self.owner, simulated.navigation_task, pilot.pk, seed=1, recipe="typical", now=over)
        self.assertEqual([flight.contestant_id for flight in result.flights], [pilot.pk])

    def test_an_existing_contestant_must_be_on_the_task_and_the_option_is_not_combined_with_the_others(self):
        simulated, _ = self.existing_contestant_task("Contestant options task")
        other = build_task(precision_route_geojson(legs=LEGS), name="Contestant of another task")
        self.manage(other)
        task = simulated.navigation_task
        before = (Person.objects.count(), Contestant.objects.count(), ContestantReceivedPosition.objects.count())
        with self.assertRaisesMessage(CommandError, "has no contestant"):
            run(task=task.name, contest=task.contest.name, contestant=other.contestant.pk)
        with self.assertRaisesMessage(CommandError, "has no contestant"):
            run(task=task.name, contest=task.contest.name, contestant=987654321)
        for options in ({"flights": 2}, {"spacing_seconds": "30-60"}, {"remove": True}):
            with self.subTest(options), self.assertRaisesMessage(CommandError, "cannot be combined"):
                run(task=task.name, contest=task.contest.name, contestant=simulated.contestant.pk, **options)
        self.assertEqual(
            (Person.objects.count(), Contestant.objects.count(), ContestantReceivedPosition.objects.count()), before
        )

    @override_settings(DEBUG=False)
    def test_the_contestant_option_is_refused_outside_development_too(self):
        simulated, _ = self.existing_contestant_task("Refused contestant task")
        with self.assertRaisesMessage(CommandError, "only runs in development"):
            run(task=simulated.navigation_task.name, contestant=simulated.contestant.pk)
        self.assertFalse(ContestantReceivedPosition.objects.filter(contestant=simulated.contestant).exists())

    def test_a_precision_task_with_the_typical_recipe(self):
        simulated = build_task(precision_route_geojson(legs=LEGS, hidden_gates={1: (0.5,)}), name="Precision task")
        self.manage(simulated)
        flights = run_json(simulated.navigation_task, recipe="typical")
        self.assertEqual(flights["recipe"], "typical")
        self.assertEqual({item["role"] for item in flights["contestants"]}, {"typical"})
        self.assertTrue(all(item["deviations"] for item in flights["contestants"]))
        for item in flights["contestants"]:
            self.assertTrue(ContestantTrack.objects.get(contestant_id=item["id"]).calculator_finished)
        clean = run_json(simulated.navigation_task, recipe="clean", flights=1)
        self.assertEqual(clean["contestants"][0]["deviations"], [])
        self.assertEqual(own_persons().count(), 1)

    def test_the_wide_recipe_gives_the_first_pilot_a_perfect_flight_and_the_others_a_wide_turn_at_the_gate_asked_for(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Wide task")
        self.manage(simulated)
        flights = run_json(simulated.navigation_task, recipe="wide", wide_gate="TP2", wide_metres=450.0)
        self.assertEqual(flights["recipe"], "wide")
        self.assertEqual([item["role"] for item in flights["contestants"]], ["clean", "wide turn"])
        self.assertEqual(flights["contestants"][0]["deviations"], [])
        wide = " ".join(flights["contestants"][1]["deviations"])
        self.assertIn("TP2", wide)
        self.assertIn("450", wide)
        for item in flights["contestants"]:
            self.assertTrue(ContestantTrack.objects.get(contestant_id=item["id"]).calculator_finished)

    def test_the_paths_recipe_gives_each_later_pilot_the_offsets_asked_for_and_nothing_else(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Paths task")
        self.manage(simulated)
        flights = run_json(
            simulated.navigation_task, flights=3, recipe="paths", paths="TP1:600,TP2:600;TP2:-450"
        )
        self.assertEqual(flights["recipe"], "paths")
        self.assertEqual([item["role"] for item in flights["contestants"]], ["clean", "wide turn", "wide turn"])
        self.assertEqual(flights["contestants"][0]["deviations"], [])
        self.assertEqual(len(flights["contestants"][1]["deviations"]), 2)  # the two offsets and no timing error
        first = " ".join(flights["contestants"][1]["deviations"])
        self.assertIn("TP1", first)
        self.assertIn("TP2", first)
        self.assertIn("600", first)
        second = flights["contestants"][2]["deviations"]
        self.assertEqual(len(second), 1)
        self.assertIn("TP2", second[0])
        self.assertIn("-450", second[0])
        for item in flights["contestants"]:
            self.assertTrue(ContestantTrack.objects.get(contestant_id=item["id"]).calculator_finished)

    def test_the_paths_recipe_and_the_paths_option_need_each_other_and_a_gate_of_the_route(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Bad paths task")
        self.manage(simulated)
        task = simulated.navigation_task
        before = own_persons().count()
        for options in (
            {"recipe": "paths"},
            {"recipe": "wide", "paths": "TP2:300"},
            {"recipe": "paths", "paths": "TP2"},
            {"recipe": "paths", "paths": "TP2:far"},
            {"recipe": "paths", "paths": "Nowhere:300"},
        ):
            with self.assertRaises(CommandError, msg=str(options)):
                run_json(task, **options)
        self.assertEqual(own_persons().count(), before)

    def test_the_plain_report_says_what_was_made(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Report task")
        self.manage(simulated)
        output = run(task="Report task", flights=1)
        self.assertIn("Live map: /competition-map/", output)
        self.assertIn("Replay:", output)
        self.assertIn("LN-TP", output)

    def test_stdout_is_only_the_json(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Json task")
        self.manage(simulated)
        output = run(task="Json task", flights=1, json=True)
        self.assertEqual(output[0], "{")
        self.assertEqual(json.loads(output)["task"]["name"], "Json task")

    @override_settings(DEBUG=False)
    def test_it_refuses_outside_development_and_changes_nothing(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Refused task")
        self.manage(simulated)
        before = (Person.objects.count(), Contestant.objects.count())
        with self.assertRaisesMessage(CommandError, "only runs in development"):
            run(task="Refused task")
        self.assertEqual((Person.objects.count(), Contestant.objects.count()), before)

    def test_what_cannot_be_found_or_is_not_the_owners_is_refused_before_anything_changes(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Not mine")
        before = (Person.objects.count(), Contestant.objects.count())
        with self.assertRaisesMessage(CommandError, "in a contest that owner@example.com manages"):
            run(task="Not mine")  # the owner has no right to the contest
        self.manage(simulated)
        with self.assertRaisesMessage(CommandError, "There is no navigation task 'Missing'"):
            run(task="Missing")
        with self.assertRaisesMessage(CommandError, "There is no user"):
            run(task="Not mine", owner="nobody@example.com")
        with self.assertRaisesMessage(CommandError, "The recipe must be"):
            run(task="Not mine", recipe="wild")
        with self.assertRaisesMessage(CommandError, "between 1 and"):
            run(task="Not mine", flights=0)
        twin = build_task(precision_route_geojson(legs=LEGS), name="Not mine")  # the same name in another contest
        self.manage(twin)
        before = (Person.objects.count(), Contestant.objects.count())
        with self.assertRaisesMessage(CommandError, "several tasks called"):
            run(task="Not mine")
        self.assertEqual((Person.objects.count(), Contestant.objects.count()), before)
        self.assertEqual(NavigationTask.objects.filter(name="Not mine").count(), 2)
        self.assertEqual(Contest.objects.filter(navigationtask__name="Not mine").distinct().count(), 2)

    def flown_with_errors(self, simulated, recipe=None):
        """Two pilots on the task (the clean one and a typical one, as the mixed recipe gives from two flights): what they were
        given and what they scored."""
        self.manage(simulated)
        options = {"recipe": recipe} if recipe else {}
        flights = run_json(simulated.navigation_task, **options)
        by_role = {item["role"]: item for item in flights["contestants"]}
        for item in flights["contestants"]:
            self.assertTrue(ContestantTrack.objects.get(contestant_id=item["id"]).calculator_finished)
            self.assertIsNotNone(item["score"])
        return flights, by_role

    def assertImperfect(self, flights, by_role):
        """A flight goes wrong in this task: a pilot has errors listed, the clean one none, and the scores are not all the same
        (so the best of them is better than another)."""
        self.assertEqual(by_role["clean"]["deviations"], [])
        self.assertTrue(by_role["typical"]["deviations"], by_role)
        scores = [item["score"] for item in flights["contestants"]]
        self.assertGreater(len(set(scores)), 1, f"every pilot scored the same: {by_role}")

    def test_a_contract_task_gets_flights_that_go_wrong(self):
        flights, by_role = self.flown_with_errors(build_contract())
        self.assertImperfect(flights, by_role)
        self.assertRegex(" ".join(by_role["typical"]["deviations"]), r"(MP|FP) [+-]\d+ s")
        self.assertGreater(by_role["clean"]["score"], by_role["typical"]["score"])  # contract scores: the more the better

    def test_a_hunt_task_gets_flights_that_go_wrong(self):
        flights, by_role = self.flown_with_errors(build_hunt(TURNPOINT_HUNT), recipe="mixed")
        self.assertImperfect(flights, by_role)
        self.assertRegex(" ".join(by_role["typical"]["deviations"]), r"CP\d [+-]\d+ s")

    def test_a_circle_task_gets_flights_that_go_wrong(self):
        flights, by_role = self.flown_with_errors(build_circle())
        self.assertImperfect(flights, by_role)
        self.assertIn("radius", by_role["typical"]["deviations"][0])
        self.assertGreater(by_role["clean"]["score"], by_role["typical"]["score"])

    def test_a_duration_task_gets_flights_that_go_wrong(self):
        flights, by_role = self.flown_with_errors(build_duration())
        self.assertImperfect(flights, by_role)
        self.assertIn("airborne", by_role["typical"]["deviations"][0])
        self.assertGreater(by_role["clean"]["score"], by_role["typical"]["score"])

    def test_a_poker_run_gets_flights_that_leave_a_gate_out(self):
        flights, by_role = self.flown_with_errors(build_poker())
        self.assertImperfect(flights, by_role)
        self.assertIn("not flown", by_role["typical"]["deviations"][0])

    def test_the_typical_recipe_makes_every_pilot_of_a_contract_task_imperfect(self):
        flights, _ = self.flown_with_errors(build_contract(), recipe="typical")
        self.assertTrue(all(item["deviations"] for item in flights["contestants"]), flights["contestants"])

    def test_the_busy_window_is_in_the_json_and_a_close_spacing_makes_the_pilots_take_off_together(self):
        simulated = build_task(precision_route_geojson(legs=LEGS), name="Busy task")
        self.manage(simulated)
        task = simulated.navigation_task
        flights = run_json(task, spacing_seconds="30-30")
        contestants = [Contestant.objects.get(pk=item["id"]) for item in flights["contestants"]]
        self.assertEqual((contestants[1].takeoff_time - contestants[0].takeoff_time).total_seconds(), 30)
        window = flights["busy_window"]
        self.assertEqual((window["airborne"], window["pilots"]), (1, 2))
        self.assertGreater(window["seconds"], 300)
        self.assertEqual(flights["replay_path_busy"], f"{flights['replay_path']}&time={window['start']}")
        with self.assertRaisesMessage(CommandError, "--spacing-seconds"):
            run(task=task.name, contest=task.contest.name, spacing_seconds="2")
        output = run(task=task.name, contest=task.contest.name, flights=2, spacing_seconds="30-30")
        self.assertIn("Busy from", output)

    def test_a_route_with_a_curved_leg_gets_errors_on_real_gates_only_for_every_recipe_and_seed(self):
        simulated = build_task(
            curve_with_hidden_gates_route_geojson(hidden_timing=True), name="Curved task", whole_second_gate_times=True
        )
        self.manage(simulated)
        task = simulated.navigation_task
        for recipe, seed, flights in (("typical", 1, 2), ("typical", 2, 2), ("typical", 3, 2), ("mixed", 1, 4), ("mixed", 2, 4)):
            with self.subTest(recipe=recipe, seed=seed):
                result = run_json(task, recipe=recipe, seed=seed, flights=flights)
                self.assertEqual(len(result["contestants"]), flights)
                for item in result["contestants"]:
                    self.assertTrue(ContestantTrack.objects.get(contestant_id=item["id"]).calculator_finished)
                    self.assertFalse([d for d in item["deviations"] if "Curve" in d], item["deviations"])
                if recipe == "typical":
                    self.assertTrue(any(item["deviations"] for item in result["contestants"]))
