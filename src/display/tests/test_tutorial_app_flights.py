"""The tutorial_app_flights command (display.services.tutorial_app_flights): flights of the tutorial account itself, for
filming the mobile app. TransactionTestCase for the same reason as test_tutorial_flights (the score is written by a thread of
the calculator). One flight over at most, to keep the file quick."""

import datetime
import io
import json
import os
import tempfile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from guardian.shortcuts import assign_perm

from display.calculators.tests.flight_simulator import build_task, precision_route_geojson
from display.models import Aeroplane, Contest, Contestant, ContestantTrack, Crew, MyUser, Person, Team
from display.services import tutorial_app_flights, tutorial_seed

EMAIL = "tutorials@demo.invalid"
LEGS = ((120.0, 5000.0), (50.0, 5000.0), (335.0, 5000.0), (60.0, 5000.0))


def run_json(task, *arguments):
    out = io.StringIO()
    call_command(
        "tutorial_app_flights", "--owner", EMAIL, "--task", task.name, "--contest", task.contest.name, "--json", *arguments, stdout=out
    )
    return json.loads(out.getvalue())


def run_own_json(*arguments):
    """Without --task: the command's own contest."""
    out = io.StringIO()
    call_command("tutorial_app_flights", "--owner", EMAIL, "--json", *arguments, stdout=out)
    return json.loads(out.getvalue())


@override_settings(DEBUG=True)
class TutorialAppFlights(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.owner = MyUser.objects.create(email=EMAIL)
        self.person = Person.objects.create(first_name="Ace", last_name="Demo", email=EMAIL)
        simulated = build_task(precision_route_geojson(legs=LEGS, hidden_gates={1: (0.5,)}), name="App task")
        self.task = simulated.navigation_task
        assign_perm("display.change_contest", self.owner, self.task.contest)

    def own_teams(self):
        return Team.objects.filter(aeroplane__registration__startswith=f"LN-TA{self.owner.pk}-{self.task.pk}-")

    def test_refused_outside_development_and_nothing_is_made(self):
        before = Contestant.objects.count()
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run_json(self.task)
        self.assertEqual(Contestant.objects.count(), before)

    def test_a_flight_over_is_scored_and_one_ahead_is_not_and_running_again_replaces_them(self):
        bystander = Contestant.objects.filter(navigation_task=self.task).first()
        crews_before = Crew.objects.filter(member1=self.person).count()
        with tempfile.TemporaryDirectory() as folder:
            gpx = os.path.join(folder, "live.gpx")
            first = run_json(self.task, "--past", "1", "--ahead-minutes", "25", "--gpx", gpx)
            now = datetime.datetime.now(datetime.timezone.utc)
            past, ahead = first["flights"]
            with self.subTest("the flight over is scored and in the past"):
                self.assertEqual(past["kind"], "past")
                self.assertIsNotNone(past["score"])
                contestant = Contestant.objects.get(pk=past["contestant_id"])
                self.assertTrue(ContestantTrack.objects.get(contestant=contestant).calculator_finished)
                self.assertLess(contestant.finished_by_time, now)
                self.assertEqual(contestant.team.crew.member1, self.person)
            with self.subTest("the flight ahead has no track, an upcoming tracker window and a GPX file"):
                self.assertEqual(ahead["kind"], "ahead")
                upcoming = Contestant.objects.get(pk=ahead["contestant_id"])
                self.assertGreater(upcoming.tracker_start_time, now)
                self.assertGreater(upcoming.takeoff_time, now + datetime.timedelta(minutes=20))
                self.assertFalse(ContestantTrack.objects.filter(contestant=upcoming, calculator_finished=True).exists())
                self.assertEqual(ahead["gpx_path"], gpx)
                with open(gpx, encoding="utf-8") as stream:
                    self.assertIn("<trkpt", stream.read())
            with self.subTest("the task shows the live score in the app"):
                self.task.refresh_from_db()
                self.assertTrue(self.task.show_live_score_in_app)
            with self.subTest("the account is untouched and the numbers follow the contestants of the task"):
                self.assertEqual(Person.objects.filter(email=EMAIL).count(), 1)
                self.assertEqual(Crew.objects.filter(member1=self.person).count(), max(crews_before, 1))
                self.assertGreater(past["number"], bystander.contestant_number)
            self.assertEqual(self.own_teams().count(), 2)
            second = run_json(self.task, "--past", "1")
        self.assertEqual(second["removed"], 2)
        self.assertEqual(len(second["flights"]), 1)
        self.assertEqual(self.own_teams().count(), 1)
        self.assertFalse(Contestant.objects.filter(pk=ahead["contestant_id"]).exists())
        self.assertTrue(Contestant.objects.filter(pk=bystander.pk).exists())

    def test_remove_leaves_the_account_and_the_other_contestants(self):
        run_json(self.task, "--past", "0", "--ahead-minutes", "30")
        self.assertEqual(self.own_teams().count(), 1)
        removed = run_json(self.task, "--remove")
        self.assertEqual(removed["removed"], 1)
        self.assertEqual(removed["flights"], [])
        self.assertEqual(self.own_teams().count(), 0)
        self.assertFalse(Aeroplane.objects.filter(registration__startswith="LN-TA").exists())
        self.assertTrue(Person.objects.filter(email=EMAIL).exists())

    def test_a_gpx_file_needs_a_flight_ahead(self):
        with self.assertRaises(CommandError):
            run_json(self.task, "--gpx", "/tmp/never.gpx")


@override_settings(DEBUG=True)
class TutorialAppFlightsOwnContest(TransactionTestCase):
    """The account's flights live in a contest of their own ("Starmoen Club Day"), never in the demonstration contest."""

    def setUp(self):
        super().setUp()
        self.owner = MyUser.objects.create(email=EMAIL)
        self.person = Person.objects.create(first_name="Ace", last_name="Demo", email=EMAIL)

    def demonstration_state(self, demo):
        task = demo.navigationtask_set.get()
        return sorted(task.contestant_set.values_list("pk", "contestant_number", "team__aeroplane__registration"))

    def test_flights_go_to_a_contest_of_their_own_and_running_again_keeps_one_contest_and_the_demonstration_untouched(self):
        seeded = tutorial_seed.seed(EMAIL, flights=2, seed=1)
        demo = seeded.demo_contest
        before = self.demonstration_state(demo)
        self.assertEqual(len(before), 2)
        names = [str(c.team.crew.member1) for c in demo.navigationtask_set.get().contestant_set.order_by("contestant_number")]
        self.assertNotIn("Ace Demo", names, "the account's own name is not a pilot of the demonstration field")

        first = run_own_json("--past", "1", "--ahead-minutes", "30")
        self.assertEqual(first["contest"]["name"], tutorial_seed.APP_CONTEST_NAME)
        self.assertNotEqual(first["contest"]["id"], demo.pk)
        self.assertEqual(first["task"]["name"], tutorial_seed.DEMO_TASK_NAME)
        self.assertEqual(first["removed_from_demonstration"], 0)
        self.assertEqual([f["kind"] for f in first["flights"]], ["past", "ahead"])
        self.assertIsNotNone(first["flights"][0]["score"])
        club = Contest.objects.get(pk=first["contest"]["id"])
        self.assertEqual(club.contest_website, f"{tutorial_seed.MARKER_PREFIX}{self.owner.pk}/app")
        self.assertTrue(self.owner.has_perm("display.change_contest", club))
        self.assertEqual(self.demonstration_state(demo), before)

        second = run_own_json("--past", "1")
        self.assertEqual(second["contest"]["id"], club.pk)
        self.assertEqual(second["task"]["id"], first["task"]["id"])
        self.assertEqual(second["removed"], 2)
        self.assertEqual(len(second["flights"]), 1)
        self.assertEqual(Contest.objects.filter(name=tutorial_seed.APP_CONTEST_NAME).count(), 1)
        self.assertEqual(Contestant.objects.filter(navigation_task_id=second["task"]["id"]).count(), 1)
        self.assertEqual(self.demonstration_state(demo), before)

    def test_what_an_earlier_version_put_into_the_demonstration_contest_is_removed_and_nothing_else(self):
        demo = tutorial_seed.seed(EMAIL, flights=2, seed=1).demo_contest
        task = demo.navigationtask_set.get()
        before = self.demonstration_state(demo)
        number = max(number for _, number, _ in before)
        with tutorial_seed.seeding_environment():
            for extra in (1, 2):
                team = tutorial_app_flights._new_team(
                    self.person, tutorial_app_flights.REGISTRATION.format(owner=self.owner.pk, task=task.pk, number=number + extra)
                )
                tutorial_app_flights._make_contestant(task, team, number + extra, task.start_time + datetime.timedelta(hours=1))
        self.assertEqual(task.contestant_set.count(), 4)

        out = io.StringIO()
        call_command("tutorial_app_flights", "--owner", EMAIL, "--past", "0", "--ahead-minutes", "30", stdout=out)
        self.assertIn("Removed 2 flight(s) of the account from the demonstration contest", out.getvalue())
        self.assertEqual(self.demonstration_state(demo), before)
        self.assertFalse(Team.objects.filter(aeroplane__registration__startswith=f"LN-TA{self.owner.pk}-{task.pk}-").exists())
        self.assertTrue(Person.objects.filter(email=EMAIL).exists())

    def test_a_task_of_the_demonstration_contest_is_refused_and_nothing_is_made(self):
        demo = tutorial_seed.seed(EMAIL, flights=1, seed=1).demo_contest
        before = self.demonstration_state(demo)
        with self.assertRaises(CommandError):
            call_command(
                "tutorial_app_flights", "--owner", EMAIL, "--task", tutorial_seed.DEMO_TASK_NAME, "--contest", demo.name, stdout=io.StringIO()
            )
        self.assertEqual(self.demonstration_state(demo), before)
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.APP_CONTEST_NAME).exists())

    def test_remove_empties_the_own_contest_and_a_seed_reset_removes_it_with_the_teams(self):
        tutorial_seed.seed(EMAIL, flights=1, seed=1)
        first = run_own_json("--past", "1")
        removed = run_own_json("--remove")
        self.assertEqual(removed["removed"], 1)
        self.assertTrue(Contest.objects.filter(pk=first["contest"]["id"]).exists())
        run_own_json("--past", "1")
        tutorial_seed.seed(EMAIL, flights=1, seed=1, reset=True)
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.APP_CONTEST_NAME).exists())
        self.assertFalse(Aeroplane.objects.filter(registration__startswith="LN-TA").exists())
        self.assertTrue(Person.objects.filter(email=EMAIL).exists())

    def test_remove_without_an_own_contest_makes_nothing(self):
        removed = run_own_json("--remove")
        self.assertEqual(removed["removed"], 0)
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.APP_CONTEST_NAME).exists())


def run_club_json(*arguments):
    out = io.StringIO()
    call_command("tutorial_app_flights", "--owner", EMAIL, "--open-club-flight", "--json", *arguments, stdout=out)
    return json.loads(out.getvalue())


@override_settings(DEBUG=True)
class TutorialClubFlight(TransactionTestCase):
    """--open-club-flight: a small club contest with a flight open for registration today, which the account can book."""

    def setUp(self):
        super().setUp()
        self.owner = MyUser.objects.create(email=EMAIL)
        self.person = Person.objects.create(first_name="Ace", last_name="Demo", email=EMAIL)

    def test_refused_outside_development_and_nothing_is_made(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run_club_json()
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())

    def test_the_flight_is_in_the_list_for_today_and_nothing_is_registered_for_the_account(self):
        from display.services.open_registration import describe, open_registration_tasks_today

        made = run_club_json()
        contest = Contest.objects.get(pk=made["contest"]["id"])
        self.assertEqual(contest.name, tutorial_seed.CLUB_CONTEST_NAME)
        self.assertEqual(contest.contest_website, f"{tutorial_seed.MARKER_PREFIX}{self.owner.pk}/club")
        self.assertNotEqual(contest.name, tutorial_seed.DEMO_CONTEST_NAME)
        task = contest.navigationtask_set.get()
        self.assertTrue(task.allow_self_management)
        self.assertRegex(task.name, r"^\w+day (morning|afternoon|evening) navigation$")
        now = datetime.datetime.now(datetime.timezone.utc)
        listed = open_registration_tasks_today("Europe/Oslo", now, self.owner)
        self.assertEqual([item.pk for item in listed], [task.pk])
        described = describe(listed[0], now)
        self.assertTrue(described["is_open_now"])
        self.assertIsNotNone(described["latitude"])
        self.assertEqual(described["task_type"]["coarse_family"], "precision")
        # Not listed for a stranger: the task is private
        stranger = MyUser.objects.create(email="stranger@example.invalid")
        self.assertEqual(list(open_registration_tasks_today("Europe/Oslo", now, stranger)), [])
        # The account has its team in the contest (aeroplane and club, as the booking form needs) but no flight
        contest_team = contest.contestteam_set.get(team__crew__member1=self.person)
        self.assertEqual(contest_team.team.club.name, tutorial_seed.CLUB_NAME)
        self.assertTrue(contest_team.team.aeroplane.registration.startswith(f"LN-TA{self.owner.pk}-"))
        self.assertFalse(task.contestant_set.filter(team=contest_team.team).exists())
        # A few other club pilots have flights ahead, with a start time
        others = task.contestant_set.all()
        self.assertEqual(others.count(), 3)
        self.assertTrue(all(item.takeoff_time > now for item in others))

    def test_the_account_registers_by_the_websites_own_endpoint_and_the_flight_order_is_queued(self):
        from unittest.mock import patch

        from django.urls import reverse
        from rest_framework.test import APIClient

        made = run_club_json()
        task = Contest.objects.get(pk=made["contest"]["id"]).navigationtask_set.get()
        contest_team = task.contest.contestteam_set.get(team__crew__member1=self.person)
        client = APIClient()
        client.force_authenticate(user=self.owner)
        start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
        with patch("display.tasks.generate_and_maybe_notify_flight_order.apply_async") as queued:
            with tutorial_seed.seeding_environment():
                response = client.put(
                    reverse("navigationtasks-contestant-self-registration", kwargs={"contest_pk": task.contest_id, "pk": task.pk}),
                    data={
                        "starting_point_time": start.isoformat(),
                        "contest_team": contest_team.pk,
                        "adaptive_start": False,
                        "wind_speed": 0,
                        "wind_direction": 0,
                        "flight_mode": "real",
                    },
                    format="json",
                )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(queued.call_count, 1)
        self.assertEqual(queued.call_args[0][0][1], EMAIL)
        self.assertTrue(task.contestant_set.filter(team=contest_team.team, self_registered=True).exists())

    def test_as_pilot_the_account_is_an_ordinary_pilot_of_a_public_club_and_can_still_register(self):
        from unittest.mock import patch

        from django.urls import reverse
        from rest_framework.test import APIClient

        from display.services.open_registration import open_registration_tasks_today

        made = run_club_json("--as-pilot")
        contest = Contest.objects.get(pk=made["contest"]["id"])
        task = contest.navigationtask_set.get()
        self.assertTrue(contest.is_public)
        self.assertTrue(task.is_public)
        self.assertFalse(self.owner.has_perm("display.change_contest", contest))
        self.assertFalse(self.owner.has_perm("display.delete_contest", contest))
        # A stranger finds it now, which is how a pilot does
        now = datetime.datetime.now(datetime.timezone.utc)
        stranger = MyUser.objects.create(email="stranger@example.invalid")
        self.assertEqual([item.pk for item in open_registration_tasks_today("Europe/Oslo", now, stranger)], [task.pk])
        # The account still has its team and still registers through the website's own endpoint
        contest_team = contest.contestteam_set.get(team__crew__member1=self.person)
        client = APIClient()
        client.force_authenticate(user=self.owner)
        start = now + datetime.timedelta(hours=1)
        with patch("display.tasks.generate_and_maybe_notify_flight_order.apply_async"):
            with tutorial_seed.seeding_environment():
                response = client.put(
                    reverse("navigationtasks-contestant-self-registration", kwargs={"contest_pk": contest.pk, "pk": task.pk}),
                    data={
                        "starting_point_time": start.isoformat(),
                        "contest_team": contest_team.pk,
                        "adaptive_start": False,
                        "wind_speed": 0,
                        "wind_direction": 0,
                        "flight_mode": "real",
                    },
                    format="json",
                )
        self.assertEqual(response.status_code, 201, response.content)
        # Run again without the flag: the account is the organiser of a private contest again
        again = run_club_json()
        contest = Contest.objects.get(pk=again["contest"]["id"])
        self.assertFalse(contest.is_public)
        self.assertFalse(contest.navigationtask_set.get().is_public)
        self.assertTrue(self.owner.has_perm("display.change_contest", contest))

    def test_running_again_keeps_one_contest_removes_flights_and_follows_the_clock(self):
        first = run_club_json()
        task = Contestant.objects.filter(navigation_task_id=first["task"]["id"]).first().navigation_task
        Contestant.objects.filter(navigation_task=task).first().delete()
        second = run_club_json()
        self.assertEqual(first["contest"]["id"], second["contest"]["id"])
        self.assertEqual(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).count(), 1)
        self.assertEqual(second["removed_flights"], 2)
        self.assertEqual(Contestant.objects.filter(navigation_task=task).count(), 3)
        self.assertEqual(Person.objects.filter(email__startswith=f"demo-pilot-{self.owner.pk}-9").count(), 3)
        self.assertEqual(Crew.objects.filter(member1=self.person).count(), 1)

    def test_remove_and_the_seed_reset_remove_everything_it_made_and_leave_the_account(self):
        from display.models import Club

        tutorial_seed.seed(EMAIL, flights=1, seed=1)
        run_club_json()
        removed = run_club_json("--remove")
        self.assertTrue(removed["removed"])
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())
        self.assertFalse(Club.objects.filter(name=tutorial_seed.CLUB_NAME).exists())
        self.assertFalse(Aeroplane.objects.filter(registration__startswith=f"LN-TA{self.owner.pk}-C").exists())
        run_club_json()
        tutorial_seed.seed(EMAIL, flights=1, seed=1, reset=True)
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())
        self.assertFalse(Club.objects.filter(name=tutorial_seed.CLUB_NAME).exists())
        self.assertFalse(Person.objects.filter(email__startswith=f"demo-pilot-{self.owner.pk}-9").exists())
        self.assertTrue(Person.objects.filter(email=EMAIL).exists())


@override_settings(DEBUG=True)
class TutorialClubContractFlight(TransactionTestCase):
    """--open-club-flight --task-type contract_navigation: the club's task is a 2.A3 task the pilot books and then declares."""

    def setUp(self):
        super().setUp()
        self.owner = MyUser.objects.create(email=EMAIL)
        self.person = Person.objects.create(first_name="Ace", last_name="Demo", email=EMAIL)

    def _book(self, contest, task, *, queued):
        from django.urls import reverse
        from rest_framework.test import APIClient

        contest_team = contest.contestteam_set.get(team__crew__member1=self.person)
        client = APIClient()
        client.force_authenticate(user=self.owner)
        start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)
        with tutorial_seed.seeding_environment():
            response = client.put(
                reverse("navigationtasks-contestant-self-registration", kwargs={"contest_pk": contest.pk, "pk": task.pk}),
                data={
                    "starting_point_time": start.isoformat(),
                    "contest_team": contest_team.pk,
                    "adaptive_start": False,
                    "wind_speed": 0,
                    "wind_direction": 0,
                    "flight_mode": "real",
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)
        return client, response.json()["id"]

    def test_refused_outside_development_and_nothing_is_made(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run_club_json("--task-type", "contract_navigation")
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())

    def test_the_task_is_a_public_contract_navigation_task_with_catalogue_points_and_self_management(self):
        from display.utilities.task_types import CONTRACT_NAVIGATION_TIME_CONTROLS

        made = run_club_json("--as-pilot", "--task-type", "contract_navigation")
        self.assertEqual(made["task"]["type"], "contract_navigation")
        contest = Contest.objects.get(pk=made["contest"]["id"])
        task = contest.navigationtask_set.get()
        self.assertEqual(task.task_subtype, CONTRACT_NAVIGATION_TIME_CONTROLS)
        self.assertRegex(task.name, r"^\w+day (morning|afternoon|evening) contract navigation$")
        self.assertTrue(task.allow_self_management)
        self.assertTrue(task.is_public)
        self.assertTrue(contest.is_public)
        self.assertFalse(self.owner.has_perm("display.change_contest", contest))
        features = task.editable_route.route["features"]
        self.assertEqual([f["properties"]["name"] for f in features if f["properties"]["featureType"] == "route_waypoint"], ["SP", "MP", "FP"])
        self.assertEqual(len([f for f in features if f["properties"]["featureType"] == "catalogue_turnpoint"]), 5)
        self.assertEqual(task.contestant_set.count(), 3)

    def test_booking_waits_for_the_declaration_and_saving_it_queues_the_flight_order(self):
        from unittest.mock import patch

        from django.urls import reverse

        made = run_club_json("--as-pilot", "--task-type", "contract_navigation")
        contest = Contest.objects.get(pk=made["contest"]["id"])
        task = contest.navigationtask_set.get()
        with patch("display.tasks.generate_and_maybe_notify_flight_order.apply_async") as queued:
            client, contestant_id = self._book(contest, task, queued=False)
            self.assertEqual(queued.call_count, 0)
            declared = client.put(
                reverse("declarations-detail", kwargs={"pk": contestant_id}),
                data={"declaration_payload": {"declared_before_mp": ["TP 1"], "declared_after_mp": ["TP 3"], "declared_t_seconds": 420}},
                format="json",
            )
            self.assertEqual(declared.status_code, 200, declared.content)
            self.assertEqual(queued.call_count, 1)
        self.assertEqual(declared.json()["status"]["state"], "complete")

    def test_running_again_keeps_the_task_and_the_other_kind_replaces_it_both_ways(self):
        first = run_club_json("--task-type", "contract_navigation")
        second = run_club_json("--task-type", "contract_navigation")
        self.assertEqual(first["task"]["id"], second["task"]["id"])
        precision = run_club_json()
        self.assertEqual(precision["contest"]["id"], first["contest"]["id"])
        self.assertEqual(precision["task"]["type"], "precision")
        contest = Contest.objects.get(pk=precision["contest"]["id"])
        task = contest.navigationtask_set.get()
        self.assertIsNone(task.task_subtype)
        self.assertRegex(task.name, r"^\w+day (morning|afternoon|evening) navigation$")
        self.assertEqual(task.contestant_set.count(), 3)
        back = run_club_json("--task-type", "contract_navigation")
        self.assertEqual(Contest.objects.get(pk=back["contest"]["id"]).navigationtask_set.count(), 1)
        self.assertEqual(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).count(), 1)

    def test_remove_and_the_seed_reset_remove_the_contract_task_and_its_route(self):
        from display.models import EditableRoute, NavigationTask

        run_club_json("--task-type", "contract_navigation")
        removed = run_club_json("--task-type", "contract_navigation", "--remove")
        self.assertTrue(removed["removed"])
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())
        self.assertFalse(EditableRoute.objects.filter(name__contains="contract route").exists())
        self.assertFalse(NavigationTask.objects.filter(name__contains="contract navigation").exists())
        run_club_json("--task-type", "contract_navigation")
        tutorial_seed.seed(EMAIL, flights=1, seed=1, reset=True)
        self.assertFalse(Contest.objects.filter(name=tutorial_seed.CLUB_CONTEST_NAME).exists())
        self.assertFalse(EditableRoute.objects.filter(name__contains="contract route").exists())
        self.assertTrue(Person.objects.filter(email=EMAIL).exists())
