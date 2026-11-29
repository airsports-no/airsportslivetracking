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
from display.models import Aeroplane, Contestant, ContestantTrack, Crew, MyUser, Person, Team

EMAIL = "tutorials@demo.invalid"
LEGS = ((120.0, 5000.0), (50.0, 5000.0), (335.0, 5000.0), (60.0, 5000.0))


def run_json(task, *arguments):
    out = io.StringIO()
    call_command(
        "tutorial_app_flights", "--owner", EMAIL, "--task", task.name, "--contest", task.contest.name, "--json", *arguments, stdout=out
    )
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
