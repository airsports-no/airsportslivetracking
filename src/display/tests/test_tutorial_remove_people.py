import datetime
import json
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from display.models import Aeroplane, Club, Contest, ContestTeam, Crew, MyUser, Person, Team


def run(*args):
    out = StringIO()
    call_command("tutorial_remove_people", *args, stdout=out)
    return out.getvalue()


@override_settings(DEBUG=True)
class TestTutorialRemovePeople(TestCase):
    def setUp(self):
        # Person's signals talk to Traccar: not needed here
        patcher = patch("display.signals.get_traccar_instance")
        traccar = patcher.start().return_value
        traccar.get_or_create_device.return_value = ({}, False)
        traccar.get_device.return_value = None
        self.addCleanup(patcher.stop)
        self.pilot = Person.objects.create(
            first_name="Wilhelmina", last_name="Windshear", email="wilhelmina@demo.invalid"
        )
        self.copilot = Person.objects.create(first_name="Nimbus", last_name="Tailwind", email="copilot@demo.invalid")
        self.aeroplane = Aeroplane.objects.create(registration="LN-ZQ1")
        self.club = Club.objects.create(name="Lakeside Loop Flyers")
        self.team = Team.objects.create(
            crew=Crew.objects.create(member1=self.pilot, member2=self.copilot), aeroplane=self.aeroplane, club=self.club
        )

    def arguments(self):
        return ["--email", "wilhelmina@demo.invalid", "--aeroplane", "LN-ZQ1", "--club", "Lakeside Loop Flyers"]

    def test_removes_the_named_person_team_crew_aeroplane_and_club_but_not_the_other_crew_member(self):
        run(*self.arguments())
        self.assertFalse(Person.objects.filter(email="wilhelmina@demo.invalid").exists())
        self.assertFalse(Team.objects.filter(pk=self.team.pk).exists())
        self.assertFalse(Crew.objects.filter(member1=self.pilot.pk).exists())
        self.assertFalse(Aeroplane.objects.filter(registration="LN-ZQ1").exists())
        self.assertFalse(Club.objects.filter(name="Lakeside Loop Flyers").exists())
        # Not named: stays
        self.assertTrue(Person.objects.filter(email="copilot@demo.invalid").exists())

    def test_refused_outside_development_and_nothing_removed(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run(*self.arguments())
        self.assertTrue(Person.objects.filter(email="wilhelmina@demo.invalid").exists())

    def test_an_address_that_is_not_fictional_stops_everything(self):
        with self.assertRaises(CommandError):
            run("--email", "wilhelmina@demo.invalid", "--email", "real.pilot@example.com")
        self.assertTrue(Person.objects.filter(email="wilhelmina@demo.invalid").exists())

    def test_a_team_still_in_a_contest_is_kept_with_everything_on_it(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        contest = Contest.objects.create(
            name="Kept contest", start_time=now, finish_time=now + datetime.timedelta(days=1), location="60, 11"
        )
        ContestTeam.objects.create(contest=contest, team=self.team)
        output = run(*self.arguments(), "--json")
        result = json.loads(output)
        self.assertEqual(result["removed"], [])
        self.assertEqual(len(result["kept"]), 3)
        self.assertTrue(Person.objects.filter(email="wilhelmina@demo.invalid").exists())
        self.assertTrue(Aeroplane.objects.filter(registration="LN-ZQ1").exists())
        self.assertTrue(Club.objects.filter(name="Lakeside Loop Flyers").exists())

    def test_a_person_with_an_account_is_never_removed(self):
        MyUser.objects.create(email="wilhelmina@demo.invalid")
        result = json.loads(run("--email", "wilhelmina@demo.invalid", "--json"))
        self.assertEqual(result["removed"], [])
        self.assertTrue(Person.objects.filter(email="wilhelmina@demo.invalid").exists())

    def test_names_that_do_not_exist_are_ignored_and_other_aeroplanes_and_clubs_stay(self):
        other_plane = Aeroplane.objects.create(registration="LN-ZQ2")
        other_club = Club.objects.create(name="Some Other Club")
        result = json.loads(
            run("--email", "nobody@demo.invalid", "--aeroplane", "LN-NOPE", "--club", "No Club", "--json")
        )
        self.assertEqual(result, {"removed": [], "kept": []})
        self.assertTrue(Aeroplane.objects.filter(pk=other_plane.pk).exists())
        self.assertTrue(Club.objects.filter(pk=other_club.pk).exists())

    def test_an_aeroplane_or_club_on_a_team_that_is_in_a_contest_is_kept(self):
        other = Person.objects.create(first_name="Other", last_name="Pilot", email="other@demo.invalid")
        other_team = Team.objects.create(
            crew=Crew.objects.create(member1=other), aeroplane=self.aeroplane, club=self.club
        )
        now = datetime.datetime.now(datetime.timezone.utc)
        contest = Contest.objects.create(
            name="Other contest", start_time=now, finish_time=now + datetime.timedelta(days=1), location="60, 11"
        )
        ContestTeam.objects.create(contest=contest, team=other_team)
        result = json.loads(run(*self.arguments(), "--json"))
        self.assertTrue(Aeroplane.objects.filter(registration="LN-ZQ1").exists())
        self.assertTrue(Club.objects.filter(name="Lakeside Loop Flyers").exists())
        self.assertTrue(Team.objects.filter(pk=other_team.pk).exists())
        self.assertFalse(Person.objects.filter(email="wilhelmina@demo.invalid").exists())
        self.assertTrue(any("aeroplane LN-ZQ1" in item for item in result["kept"]))

    def test_a_pilot_with_an_account_who_registered_with_the_fictional_aeroplane_loses_only_that_team(self):
        account = MyUser.objects.create(email="account@demo.invalid")
        owner = (
            Person.objects.get(email=account.email)
            if Person.objects.filter(email=account.email).exists()
            else Person.objects.create(first_name="Ace", last_name="Demo", email=account.email)
        )
        crew = Crew.objects.create(member1=owner)
        other_plane = Aeroplane.objects.create(registration="LN-OTHER")
        kept_team = Team.objects.create(crew=crew, aeroplane=other_plane)
        Team.objects.create(crew=crew, aeroplane=self.aeroplane, club=self.club)
        run("--aeroplane", "LN-ZQ1", "--club", "Lakeside Loop Flyers")
        self.assertTrue(Team.objects.filter(pk=kept_team.pk).exists())
        self.assertTrue(Crew.objects.filter(pk=crew.pk).exists())
        self.assertTrue(Person.objects.filter(pk=owner.pk).exists())
        # The first team (Wilhelmina and Nimbus) is on the same aeroplane and goes too, and then the aeroplane and the club
        self.assertFalse(Team.objects.filter(pk=self.team.pk).exists())
        self.assertFalse(Aeroplane.objects.filter(registration="LN-ZQ1").exists())
        self.assertFalse(Club.objects.filter(name="Lakeside Loop Flyers").exists())
