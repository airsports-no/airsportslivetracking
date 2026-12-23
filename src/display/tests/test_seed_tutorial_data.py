"""The seed_tutorial_data command (display.services.tutorial_seed): the tutorial contest and the demonstration contest.

TransactionTestCase: the score of a flight is written by a thread of the calculator that must see committed data.

The flights are scored by the real calculators in this process (as the command does), with a few pilots to keep the file
quick. Traccar is mocked as in test_test_flights.
"""

import datetime
import io
import json
import tempfile
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from guardian.shortcuts import get_perms
from rest_framework.test import APIClient

from display.models import (
    Aeroplane,
    Contest,
    ContestantReceivedPosition,
    ContestantTrack,
    ContestTeam,
    Contestant,
    Crew,
    EditableRoute,
    MyUser,
    NavigationTask,
    Person,
    Route,
    ScoreLogEntry,
    Team,
)
from display.services import tutorial_seed
from display.services.synthetic_flight import LateralOffset
from display.services.synthetic_flight_choices import synthetic_flight_for, task_type_definition
from display.utilities.task_types import LEGACY_PRECISION
from display.viewsets import score_data_version

FLIGHTS = 4
SEED = 5
DAY = datetime.date(2024, 6, 12)  # long ago: the flights are on the day itself
TRACCAR_TARGETS = (
    "display.models.contestant.get_traccar_instance",
    "display.signals.get_traccar_instance",
    "display.calculators.contestant_processor.get_traccar_instance",
)


def run(owner="owner@example.com", **options):
    options.setdefault("flights", FLIGHTS)
    options.setdefault("seed", SEED)
    options.setdefault("date", DAY.isoformat())
    out = io.StringIO()
    call_command("seed_tutorial_data", owner=owner, stdout=out, **options)
    return out.getvalue()


def counts():
    return {
        "contests": Contest.objects.count(),
        "tasks": NavigationTask.objects.count(),
        "routes": Route.objects.count(),
        "editable routes": EditableRoute.objects.count(),
        "contestants": Contestant.objects.count(),
        "teams": Team.objects.count(),
        "crews": Crew.objects.count(),
        "persons": Person.objects.count(),
        "aeroplanes": Aeroplane.objects.count(),
        "contest teams": ContestTeam.objects.count(),
        "positions": ContestantReceivedPosition.objects.count(),
        "score log": ScoreLogEntry.objects.count(),
    }


@override_settings(DEBUG=True)
class Seeded(TransactionTestCase):
    """The command is run once, for four pilots, and what it made is looked at from every side."""

    def test_what_the_command_makes(self):
        self.owner = MyUser.objects.create(email="owner@example.com")
        self.output = run()  # no Traccar mock: the command replaces the client itself
        self.tutorial = Contest.objects.get(name=tutorial_seed.TUTORIAL_CONTEST_NAME)
        self.demo = Contest.objects.get(name=tutorial_seed.DEMO_CONTEST_NAME)
        self.task = self.demo.navigationtask_set.get()
        for check in (
            self.check_tutorial_contest,
            self.check_owner_rights,
            self.check_task,
            self.check_pilots,
            self.check_scores,
            self.check_in_the_past,
            self.check_output,
            self.check_replay_endpoints,
            self.check_second_run_changes_nothing,
        ):
            with self.subTest(check.__name__):
                check()

    def check_tutorial_contest(self):
        self.assertEqual(self.tutorial.name, "Starmoen Training Day")
        self.assertAlmostEqual(self.tutorial.latitude, 60.8)
        self.assertAlmostEqual(self.tutorial.longitude, 11.1)
        self.assertEqual(str(self.tutorial.time_zone), "Europe/Oslo")
        self.assertEqual(self.tutorial.start_time.date(), DAY)
        self.assertEqual(self.tutorial.contestteam_set.count(), 4)
        self.assertFalse(self.tutorial.navigationtask_set.exists())
        self.assertFalse(self.tutorial.is_public)

    def check_owner_rights(self):
        for contest in (self.tutorial, self.demo):
            self.assertEqual(contest.created_by, self.owner)
            self.assertEqual(
                set(get_perms(self.owner, contest)), {"delete_contest", "view_contest", "add_contest", "change_contest"}
            )
        self.assertTrue(self.owner.has_perm("display.change_contest", self.demo))
        self.assertEqual(set(get_perms(self.owner, self.task.route)), {"view_route", "delete_route", "change_route"})
        self.assertEqual(
            set(get_perms(self.owner, self.task.editable_route)),
            {"change_editableroute", "delete_editableroute", "view_editableroute"},
        )

    def check_task(self):
        contestant = self.task.contestant_set.first()
        self.assertEqual(task_type_definition(contestant).key, LEGACY_PRECISION)
        names = [waypoint.name for waypoint in self.task.route.waypoints]
        self.assertEqual(names[0], "SP")
        self.assertEqual(names[-1], "FP")
        self.assertEqual(len([name for name in names if name.startswith("TP")]), 6)
        self.assertEqual(len([name for name in names if name.startswith("HG")]), 2)
        features = self.task.editable_route.route["features"]
        self.assertEqual(features[0]["properties"]["featureType"], "route_path")
        self.assertTrue(all(f["properties"]["featureType"] in ("route_path", "route_waypoint") for f in features))
        self.assertAlmostEqual(self.task.route.waypoints[0].latitude, 60.8, places=3)
        self.assertFalse(self.task.is_public)

    def check_pilots(self):
        contestants = list(self.task.contestant_set.order_by("contestant_number"))
        self.assertEqual(len(contestants), FLIGHTS)
        self.assertFalse(any(c.is_test_flight for c in contestants))
        self.assertEqual(len({c.team_id for c in contestants}), FLIGHTS, "a team each")
        for contestant in contestants:
            person = contestant.team.crew.member1
            self.assertTrue(person.email.endswith("@demo.invalid"), person.email)
            self.assertRegex(contestant.team.aeroplane.registration, r"^LN-DM\d+-\d+$")
            self.assertEqual(contestant.tracker_device_id, "")
            self.assertTrue(70 <= contestant.air_speed <= 110)
        self.assertGreater(len({c.air_speed for c in contestants}), 1)
        takeoffs = [c.takeoff_time for c in contestants]
        self.assertEqual(takeoffs, sorted(takeoffs))
        gaps = {(b - a).total_seconds() / 60 for a, b in zip(takeoffs, takeoffs[1:])}
        self.assertTrue(gaps <= {3.0, 4.0, 5.0}, gaps)
        self.assertEqual(Person.objects.filter(first_name="Ace", last_name="Demo").count(), 0, "the field has no pilot named after the account")
        self.assertEqual(contestants[0].team.crew.member1.first_name, "Skipper")

    def check_scores(self):
        tracks = {c.pk: ContestantTrack.objects.get(contestant=c) for c in self.task.contestant_set.all()}
        self.assertTrue(all(track.calculator_finished for track in tracks.values()))
        scores = sorted(track.score for track in tracks.values())
        self.assertGreater(len(set(scores)), 1, scores)
        plans = tutorial_seed.make_plans(FLIGHTS, SEED)
        clean = [number for number, plan in enumerate(plans, start=1) if plan.role == tutorial_seed.ROLE_CLEAN]
        clean_scores = [tracks[self.task.contestant_set.get(contestant_number=number).pk].score for number in clean]
        self.assertEqual(min(clean_scores), scores[0], "a clean flight scores best (the fewest penalty points)")
        self.assertEqual(scores[0], 0)
        self.assertGreater(scores[-1], scores[0])

    def check_in_the_past(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        for contestant in self.task.contestant_set.all():
            self.assertLess(contestant.finished_by_time, now)

    def check_output(self):
        self.assertIn(f"{self.tutorial.pk}", self.output)
        self.assertIn(tutorial_seed.DEMO_CONTEST_NAME, self.output)
        self.assertIn(f"/competition-map/{self.demo.pk}/{self.task.pk}", self.output)
        self.assertIn("mode=playback&autoplay=true", self.output)
        self.assertIn("Skipper Slipstream", self.output)

    def check_replay_endpoints(self):
        client = APIClient()
        client.force_authenticate(self.owner)
        task = client.get(
            reverse("navigationtasks-detail", kwargs={"contest_pk": self.demo.pk, "pk": self.task.pk})
        ).json()
        self.assertEqual(len(task["contestant_set"]), FLIGHTS)
        for item in task["contestant_set"]:
            contestant = Contestant.objects.get(pk=item["id"])
            # What the map plans its requests from
            self.assertEqual(item["track_version"], contestant.track_version)
            self.assertTrue(item["first_position_time"])
            self.assertTrue(item["last_position_time"])
            self.assertLess(item["first_position_time"], item["last_position_time"])
            # The score data, by the versioned URL the page asks for
            version = score_data_version(contestant)
            data = client.get(f"/api/v1/contestant/{contestant.pk}/score_data/{version}/").json()
            self.assertTrue(data["contestant_track"]["calculator_finished"])
            self.assertEqual(data["contestant_track"]["score"], ContestantTrack.objects.get(contestant=contestant).score)
            self.assertTrue(data["gate_scores"], "a time per gate")
            # The track, in the slices of one minute the page reads (from the first position on)
            first = datetime.datetime.fromisoformat(item["first_position_time"].replace("Z", "+00:00"))
            last = datetime.datetime.fromisoformat(item["last_position_time"].replace("Z", "+00:00"))
            positions = []
            minute = int(first.timestamp() // 60)
            while minute * 60 <= last.timestamp():
                response = client.get(f"/api/v1/contestant/{contestant.pk}/slice/{minute}/{contestant.track_version}/")
                self.assertEqual(response.status_code, 200)
                positions += response.json()
                minute += 1
            self.assertGreater(len(positions), 600, "about a position a second for the whole flight")
            self.assertEqual(len(positions), contestant.contestantreceivedposition_set.count())
            self.assertTrue({"time", "latitude", "longitude", "speed", "course", "altitude"} <= set(positions[0]))
        penalised = [
            client.get(f"/api/v1/contestant/{c.pk}/score_data/{score_data_version(c)}/").json()["score_log_entries"]
            for c in self.task.contestant_set.all()
        ]
        self.assertTrue(any(penalised), "at least one flight has score events (penalties) for the leaderboard to move on")

    def check_second_run_changes_nothing(self):
        before = counts()
        pks = (self.tutorial.pk, self.demo.pk, self.task.pk)
        output = run()
        self.assertEqual(counts(), before)
        self.assertEqual(
            pks,
            (
                Contest.objects.get(name=tutorial_seed.TUTORIAL_CONTEST_NAME).pk,
                Contest.objects.get(name=tutorial_seed.DEMO_CONTEST_NAME).pk,
                NavigationTask.objects.get().pk,
            ),
        )
        self.assertIn("already there", output)


@override_settings(DEBUG=True)
class Reset(TransactionTestCase):
    def setUp(self):
        self.owner = MyUser.objects.create(email="owner@example.com")

    def make_unrelated(self):
        """A contest, task-less contestant data and a person that belong to somebody else."""
        other = MyUser.objects.create(email="somebody@example.com")
        contest = Contest(
            name="Somebody's contest",
            time_zone="Europe/Oslo",
            location="59.9,10.7",
            start_time=datetime.datetime(2024, 6, 1, 8, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2024, 6, 1, 18, tzinfo=datetime.timezone.utc),
        )
        contest.initialise(other)
        person = Person.objects.create(first_name="Real", last_name="Pilot", email="real.pilot@demo.invalid")
        lookalike = Person.objects.create(first_name="Look", last_name="Alike", email="demo-pilot-1-01@elsewhere.invalid")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration="LN-ABC")
        )
        ContestTeam.objects.create(contest=contest, team=team)
        return contest, person, lookalike, team

    def test_reset_removes_only_what_the_command_made_and_makes_it_again(self):
        contest, person, lookalike, team = self.make_unrelated()
        before = counts()
        run(flights=2)
        made = {key: counts()[key] - before[key] for key in before}
        self.assertEqual(made["contests"], 2)
        self.assertEqual(made["contestants"], 2)
        self.assertEqual(made["tasks"], 1)
        self.assertEqual(made["persons"], 2 + 4)
        old_demo = Contest.objects.get(name=tutorial_seed.DEMO_CONTEST_NAME).pk
        output = run(flights=2, reset=True)
        self.assertIn("Removed:", output)
        self.assertEqual({key: counts()[key] - before[key] for key in before}, made, "the same again, nothing left over")
        self.assertNotEqual(Contest.objects.get(name=tutorial_seed.DEMO_CONTEST_NAME).pk, old_demo)
        # The others are as they were
        self.assertTrue(Contest.objects.filter(pk=contest.pk, name="Somebody's contest").exists())
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())
        self.assertTrue(Person.objects.filter(pk=lookalike.pk).exists(), "a look-alike address is not the command's own")
        self.assertTrue(Team.objects.filter(pk=team.pk).exists())
        self.assertEqual(contest.contestteam_set.count(), 1)
        self.assertTrue(Aeroplane.objects.filter(registration="LN-ABC").exists())

    def test_a_contest_of_the_name_that_the_command_did_not_make_is_never_touched(self):
        self.make_unrelated()
        by_hand = Contest(
            name="Starmoen Training Day",
            time_zone="Europe/Oslo",
            location="60.8,11.1",
            start_time=datetime.datetime(2024, 6, 1, 8, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2024, 6, 1, 18, tzinfo=datetime.timezone.utc),
        )
        by_hand.initialise(self.owner)
        before = counts()
        for options in ({}, {"reset": True}):
            output = run(flights=1, **options)
            self.assertIn("Starmoen Training Day (owner@example.com)", output)
        self.assertTrue(Contest.objects.filter(pk=by_hand.pk, name="Starmoen Training Day", contest_website="").exists())
        self.assertEqual(by_hand.contestteam_set.count(), 0)
        self.assertEqual(Contest.objects.count(), before["contests"] + 2)
        # When the other name is taken as well, nothing is changed
        Contest.objects.filter(name="Starmoen Training Day (owner@example.com)").update(contest_website="")
        before = counts()
        with self.assertRaisesMessage(CommandError, "Nothing was changed"):
            run(flights=1, reset=True)
        self.assertEqual(counts(), before)

    def test_two_owners_each_have_a_set_of_their_own_and_a_reset_leaves_the_other_alone(self):
        second = MyUser.objects.create(email="second@example.com")
        run(flights=1)
        run(owner="second@example.com", flights=1)
        names = set(Contest.objects.values_list("name", flat=True))
        self.assertEqual(
            names,
            {
                "Starmoen Training Day",
                tutorial_seed.DEMO_CONTEST_NAME,
                "Starmoen Training Day (second@example.com)",
                f"{tutorial_seed.DEMO_CONTEST_NAME} (second@example.com)",
            },
        )
        self.assertEqual(Contest.objects.filter(created_by=second).count(), 2)
        self.assertEqual(Contestant.objects.count(), 2)
        self.assertEqual(Person.objects.filter(email__endswith="@demo.invalid").count(), 2 * 5)
        mine_before = Contest.objects.filter(created_by=self.owner).count()
        second_pks = set(Contest.objects.filter(created_by=second).values_list("pk", flat=True))
        run(flights=1, reset=True)
        self.assertEqual(Contest.objects.filter(created_by=self.owner).count(), mine_before)
        self.assertEqual(set(Contest.objects.filter(created_by=second).values_list("pk", flat=True)), second_pks)
        self.assertEqual(Contestant.objects.filter(navigation_task__contest__created_by=second).count(), 1)
        self.assertTrue(ContestantTrack.objects.get(contestant__navigation_task__contest__created_by=second).calculator_finished)
        # The second owner's reset takes only theirs
        run(owner="second@example.com", flights=1, reset=True)
        self.assertEqual(Contest.objects.filter(created_by=self.owner).count(), mine_before)
        self.assertEqual(Person.objects.filter(email__endswith="@demo.invalid").count(), 2 * 5)

    def test_an_unfinished_demonstration_is_made_again(self):
        run(flights=1)
        task = NavigationTask.objects.get()
        ContestantTrack.objects.filter(contestant__navigation_task=task).update(calculator_finished=False)
        output = run(flights=1)
        self.assertIn("unfinished", output)
        self.assertTrue(
            ContestantTrack.objects.get(contestant__navigation_task=NavigationTask.objects.get()).calculator_finished
        )
        self.assertEqual(Contest.objects.filter(name=tutorial_seed.DEMO_CONTEST_NAME).count(), 1)


@override_settings(DEBUG=True)
class Surroundings(TransactionTestCase):
    def setUp(self):
        self.owner = MyUser.objects.create(email="owner@example.com")

    def test_a_missing_owner_is_a_clear_error_and_nothing_is_made(self):
        before = counts()
        with self.assertRaisesMessage(CommandError, "no user with the e-mail address 'nobody@example.com'"):
            run(owner="nobody@example.com")
        self.assertEqual(counts(), before)

    @override_settings(DEBUG=False)
    def test_it_refuses_to_run_outside_development_and_writes_nothing(self):
        before = counts()
        with self.assertRaisesMessage(CommandError, "only runs in development"):
            run()
        self.assertEqual(counts(), before)

    def test_the_names_can_be_chosen_and_the_json_has_what_a_script_needs(self):
        output = run(flights=1, json=True, tutorial_contest_name="Name A", demo_contest_name="Name B")
        data = json.loads(output)  # only the object is on stdout
        self.assertEqual(data["tutorial_contest"]["name"], "Name A")
        self.assertEqual(data["demo_contest"]["name"], "Name B")
        demo = Contest.objects.get(name="Name B")
        task = demo.navigationtask_set.get()
        self.assertEqual(data["demo_contest"]["id"], demo.pk)
        self.assertEqual(data["task"], {"id": task.pk, "name": "Precision navigation"})
        self.assertEqual(data["live_map_path"], f"/competition-map/{demo.pk}/{task.pk}")
        self.assertEqual(data["replay_path"], f"/competition-map/{demo.pk}/{task.pk}?mode=playback&autoplay=true")
        (contestant,) = data["contestants"]
        self.assertEqual(contestant["name"], "Skipper Slipstream")
        self.assertEqual(contestant["score"], ContestantTrack.objects.get().score)
        self.assertEqual(task.editable_route.name, "Starmoen Open route")
        # a reset finds its own contests whatever their names
        run(flights=1, reset=True, tutorial_contest_name="Name A", demo_contest_name="Name B")
        self.assertEqual(Contest.objects.count(), 2)

    def test_the_wide_turn_role_comes_from_eight_flights_and_its_deviations_build_a_track(self):
        from display.services.route_geojson import precision_route_geojson
        from display.calculators.tests.flight_simulator import build_task

        self.assertEqual([p.role for p in tutorial_seed.make_plans(7, SEED)].count(tutorial_seed.ROLE_WIDE_TURN), 0)
        plans = [p for p in tutorial_seed.make_plans(8, SEED) if p.role == tutorial_seed.ROLE_WIDE_TURN]
        self.assertEqual(len(plans), 1)
        self.assertTrue(any(isinstance(d, LateralOffset) and d.metres == 700.0 for d in plans[0].deviations))
        task = build_task(
            precision_route_geojson(
                start=tutorial_seed.AREA, legs=tutorial_seed.ROUTE_LEGS, hidden_gates=tutorial_seed.HIDDEN_GATES
            )
        )
        flight = synthetic_flight_for(task.contestant, seed=1, deviations=plans[0].deviations)
        self.assertGreater(len(flight.positions), 500)

    def test_a_bad_date_and_number_of_flights_are_refused(self):
        with self.assertRaisesMessage(CommandError, "YYYY-MM-DD"):
            run(date="12/06/2024")
        with self.assertRaisesMessage(CommandError, "between 1 and"):
            run(flights=0)

    def test_traccar_that_raises_does_not_break_it_and_is_not_called(self):
        mocks = []
        patchers = [patch(target, side_effect=RuntimeError("Traccar is down")) for target in TRACCAR_TARGETS]
        for patcher in patchers:
            mocks.append(patcher.start())
            self.addCleanup(patcher.stop)
        run(flights=1)
        self.assertEqual(Contestant.objects.filter(navigation_task__contest__name=tutorial_seed.DEMO_CONTEST_NAME).count(), 1)
        self.assertTrue(ContestantTrack.objects.get().calculator_finished)
        # The command put its own in place of these for the run, and put them back
        self.assertTrue(all(isinstance(mock, MagicMock) and mock.call_count == 0 for mock in mocks))

    @override_settings(DEFAULT_FREE_CONTESTANT_LIMIT=1, ACCESS_ENFORCEMENT_MODE="enforce")
    def test_a_limit_of_one_pilot_does_not_stop_the_pilots_from_being_scored_and_is_still_enforced_after(self):
        run(flights=3)
        self.assertEqual(ContestantTrack.objects.filter(calculator_finished=True).count(), 3)
        self.assertEqual(settings.ACCESS_ENFORCEMENT_MODE, "enforce")
        self.assertEqual(settings.DEFAULT_FREE_CONTESTANT_LIMIT, 1)

    def test_the_schedule_moves_to_the_day_before_when_the_flights_would_not_be_over(self):
        plans = tutorial_seed.make_plans(FLIGHTS, SEED)
        zone_noon = datetime.datetime(2024, 6, 12, 9, 30, tzinfo=datetime.timezone.utc)  # 11:30 in Oslo
        self.assertEqual(tutorial_seed.flight_day(DAY, plans, now=zone_noon), DAY - datetime.timedelta(days=1))
        late = datetime.datetime(2024, 6, 12, 20, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(tutorial_seed.flight_day(DAY, plans, now=late), DAY)

    def test_the_recipe_is_the_same_for_the_same_seed_and_differs_between_seeds(self):
        def describe(flights, seed):
            return [
                (plan.first_name, plan.air_speed, plan.minutes_after_first, plan.role, [d.__dict__ for d in plan.deviations])
                for plan in tutorial_seed.make_plans(flights, seed)
            ]

        self.assertEqual(describe(10, 1), describe(10, 1))
        self.assertNotEqual(describe(10, 1), describe(10, 2))
        roles = [plan.role for plan in tutorial_seed.make_plans(10, 1)]
        self.assertEqual(roles.count(tutorial_seed.ROLE_CLEAN), 2)
        self.assertEqual(roles.count(tutorial_seed.ROLE_MISSED_GATE), 1)
        self.assertEqual(roles.count(tutorial_seed.ROLE_WIDE_TURN), 1)
        speeds = {plan.air_speed for plan in tutorial_seed.make_plans(10, 1)}
        self.assertTrue(all(70 <= speed <= 110 for speed in speeds))

    def test_the_fictional_names_have_flair_and_fit_a_label(self):
        pilots, teams = tutorial_seed.PILOT_NAMES, tutorial_seed.TEAM_NAMES
        self.assertGreaterEqual(len(pilots), 20)
        self.assertGreaterEqual(len(pilots), tutorial_seed.MAXIMUM_FLIGHTS, "nobody falls back to 'Pilot 31 Demo'")
        self.assertEqual(pilots[0], ("Ace", "Demo"), "the tutorial account's own name comes first (tutorial_flights)")
        field = tutorial_seed.DEMONSTRATION_PILOT_NAMES
        self.assertNotIn(("Ace", "Demo"), field, "the demonstration field has no pilot named after the logged-in account")
        self.assertEqual(field[1:], pilots[1:])
        self.assertEqual(len(field), len(pilots))
        self.assertEqual(tutorial_seed.make_plans(3, 1, names=field)[0].first_name, "Skipper")
        self.assertEqual(tutorial_seed.make_plans(3, 1)[0].first_name, "Ace")
        labels = [f"{first} {last}" for first, last in pilots + teams + field[:1]]
        self.assertEqual(len(set(labels)), len(labels))
        self.assertTrue(all(len(label) <= 18 for label in labels), [label for label in labels if len(label) > 18])
        self.assertFalse([label for label in labels if "Sample" in label or "Placeholder" in label or "Dummy" in label])

    def test_the_spacing_of_the_take_offs_can_be_chosen_without_changing_who_flies_how(self):
        default = tutorial_seed.make_plans(10, 1)
        close = tutorial_seed.make_plans(10, 1, spacing=(20, 40))
        self.assertEqual(
            [(plan.role, plan.air_speed, plan.deviations) for plan in default],
            [(plan.role, plan.air_speed, plan.deviations) for plan in close],
        )

        def gaps(plans):
            return [b.seconds_after_first - a.seconds_after_first for a, b in zip(plans, plans[1:])]

        self.assertTrue(set(gaps(default)) <= {180, 240, 300}, gaps(default))
        self.assertTrue(all(20 <= gap <= 40 for gap in gaps(close)), gaps(close))
        self.assertEqual(tutorial_seed.make_plans(10, 1, spacing=(20, 40))[3].seconds_after_first, close[3].seconds_after_first)
        self.assertEqual(close[0].seconds_after_first, 0)

    def test_the_spacing_option_is_checked(self):
        self.assertIsNone(tutorial_seed.parse_spacing(None))
        self.assertEqual(tutorial_seed.parse_spacing("45"), (45, 45))
        self.assertEqual(tutorial_seed.parse_spacing(" 30 - 60 "), (30, 60))
        for bad in ("abc", "60-30", "4", "30-5000", "-5", "1.5"):
            with self.assertRaises(tutorial_seed.SeedError, msg=bad):
                tutorial_seed.parse_spacing(bad)
        with self.assertRaisesMessage(CommandError, "--spacing-seconds"):
            run(flights=1, spacing_seconds="fast")

    def test_close_take_offs_put_the_field_in_the_air_together_and_the_pilots_have_pictures(self):
        with tempfile.TemporaryDirectory() as folder:
            storage = FileSystemStorage(location=folder, base_url="/media/")
            with patch("display.services.tutorial_avatar.default_storage", storage):
                data = json.loads(run(flights=3, spacing_seconds="20-40", json=True))
                files = storage.listdir("tutorial-avatars")[1]
            persons = Person.objects.filter(email__startswith="demo-pilot-").order_by("email")
            self.assertEqual(len(files), 3, files)
            self.assertTrue(all(person.picture.name.startswith("tutorial-avatars/") for person in persons))
            self.assertEqual(len({person.picture.name for person in persons}), 3)
        contestants = list(Contestant.objects.order_by("contestant_number"))
        gaps = [(b.takeoff_time - a.takeoff_time).total_seconds() for a, b in zip(contestants, contestants[1:])]
        self.assertTrue(all(20 <= gap <= 40 for gap in gaps), gaps)
        # Most of the field (two of three) is airborne from the take-off of the second to the landing of the first
        window = data["busy_window"]
        spans = sorted(
            (
                ContestantReceivedPosition.objects.filter(contestant=contestant).order_by("time").first().time,
                ContestantReceivedPosition.objects.filter(contestant=contestant).order_by("time").last().time,
            )
            for contestant in contestants
        )
        self.assertEqual(window["airborne"], 2)
        self.assertEqual(window["pilots"], 3)
        self.assertEqual(
            datetime.datetime.fromisoformat(window["start"].replace("Z", "+00:00")), spans[1][0]
        )
        self.assertEqual(
            datetime.datetime.fromisoformat(window["end"].replace("Z", "+00:00")), min(end for _, end in spans)
        )
        self.assertGreater(window["seconds"], 600)
        self.assertEqual(data["replay_path_busy"], f"{data['replay_path']}&time={window['start']}")
