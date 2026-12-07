"""
What a scheduling run does in a landing task (no route, no order: every flight gets the same take-off time and the task's
window): it never crashes on a team with two flights, leaves flights that have started or are locked alone, shows a plan before
it re-times anything, refuses a time outside the window, and says that the intervals do not apply.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITestCase

from display.default_scorecards.create_scorecards import create_scorecards
from display.models import Aeroplane, Contest, ContestTeam, Contestant, Crew, NavigationTask, Person, Route, Scorecard, Team
from utilities.mock_utilities import TraccarMock

UTC = datetime.timezone.utc
START = datetime.datetime(2026, 8, 1, 9, 0, tzinfo=UTC)
FINISH = datetime.datetime(2026, 8, 1, 20, 0, tzinfo=UTC)
TAKEOFF = datetime.datetime(2026, 8, 1, 10, 0, tzinfo=UTC)
LATER = datetime.datetime(2026, 8, 1, 11, 30, tzinfo=UTC)


@patch("display.contestant_scheduling.schedule_contestants.ContestantTaskCompiler")
@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestLandingTaskRun(APITestCase):
    def setUp(self):
        create_scorecards()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=TraccarMock))
        self.user = get_user_model().objects.create(email="landing-owner@example.com")
        self.client.force_login(self.user)
        self.contest = Contest.objects.create(
            name="Landing Contest", time_zone="Europe/Oslo", start_time=START, finish_time=FINISH, location="60.0,11.0"
        )
        assign_perm("view_contest", self.user, self.contest)
        assign_perm("change_contest", self.user, self.contest)
        self.task = NavigationTask.objects.create(
            name="Landing Task",
            contest=self.contest,
            route=Route.objects.create(name="Landing Route", waypoints=[], takeoff_gates=[], landing_gates=[]),
            original_scorecard=Scorecard.get_originals().get(shortcut_name="Landing"),
            start_time=START,
            finish_time=FINISH,
            wind_speed=0,
            wind_direction=0,
            minutes_to_starting_point=5,
            minutes_to_landing=5,
        )
        self.teams = [self.make_team(i) for i in range(1, 4)]
        self.url = reverse(
            "navigationtasks-schedule-contestants", kwargs={"contest_pk": self.contest.id, "pk": self.task.id}
        )

    def make_team(self, index):
        person = Person.objects.create(first_name=f"Land{index}", last_name=f"Pilot{index}", email=f"land{index}@example.com")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration=f"LN-L{index}")
        )
        return ContestTeam.objects.create(contest=self.contest, team=team, air_speed=70)

    def make_flight(self, contest_team, number, takeoff=TAKEOFF, **fields):
        values = dict(
            navigation_task=self.task,
            team=contest_team.team,
            contestant_number=number,
            takeoff_time=takeoff,
            tracker_start_time=START,
            finished_by_time=FINISH,
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        values.update(fields)
        return Contestant.objects.create(**values)

    def payload(self, teams=None, **overrides):
        data = {
            "contest_teams": [ct.pk for ct in (teams or self.teams)],
            "first_takeoff_time": TAKEOFF.isoformat(),
            "next_takeoff_time": LATER.isoformat(),
            "minutes_between_contestants_at_start": 5,
            "minutes_between_contestants_at_finish": 2,
            "minutes_for_aircraft_switch": 30,
            "minutes_for_tracker_switch": 15,
            "minutes_for_crew_switch": 15,
            "tracker_lead_time_minutes": 15,
        }
        data.update(overrides)
        return data

    def post(self, teams=None, **overrides):
        return self.client.post(self.url, self.payload(teams, **overrides), format="json")

    def takeoffs(self):
        return dict(self.task.contestant_set.values_list("pk", "takeoff_time"))

    def test_a_team_with_two_flights_has_both_re_timed_and_nothing_crashes(self, *_args):
        first = self.make_flight(self.teams[0], 1)
        second = self.make_flight(self.teams[0], 2)

        plan = self.post(dry_run=True).data["plan"]
        response = self.post(fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        takeoffs = self.takeoffs()
        self.assertEqual(LATER, takeoffs[first.pk])
        self.assertEqual(LATER, takeoffs[second.pk])
        # The teams with no flight got one, with the same time
        self.assertEqual(4, self.task.contestant_set.count())
        self.assertEqual({LATER}, set(takeoffs.values()))

    def test_a_flight_that_has_started_is_left_alone_and_its_team_gets_no_second_flight(self, *_args):
        started = self.make_flight(self.teams[0], 1)
        track = started.contestanttrack
        track.calculator_started = True
        track.save()

        response = self.post()

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        started.refresh_from_db()
        self.assertEqual(TAKEOFF, started.takeoff_time)
        self.assertEqual(1, self.task.contestant_set.filter(team=self.teams[0].team).count())
        self.assertEqual(
            [started.pk], [item["contestant"] for item in response.data["plan"]["kept_flown"]]
        )

    def test_a_locked_flight_is_left_alone(self, *_args):
        locked = self.make_flight(self.teams[1], 1, schedule_locked=True)
        response = self.post()
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        locked.refresh_from_db()
        self.assertEqual(TAKEOFF, locked.takeoff_time)
        self.assertEqual(1, self.task.contestant_set.filter(team=self.teams[1].team).count())

    def test_the_check_shows_what_would_change_and_writes_nothing(self, *_args):
        flight = self.make_flight(self.teams[0], 1)
        response = self.post(dry_run=True)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual("preview", response.data["status"])
        plan = response.data["plan"]
        self.assertEqual([flight.pk], [item["contestant"] for item in plan["retimed"]])
        self.assertEqual(2, len(plan["created"]))
        self.assertEqual([], plan["deletions"])
        self.assertTrue(plan["needs_confirmation"])
        self.assertEqual({flight.pk: TAKEOFF}, self.takeoffs())
        self.assertTrue(any("landing task" in note for note in response.data["notes"]))

    def test_a_confirmation_for_another_selection_is_refused(self, *_args):
        self.make_flight(self.teams[0], 1)
        plan = self.post(teams=[self.teams[0]], dry_run=True).data["plan"]
        refused = self.post(teams=self.teams, fingerprint=plan["fingerprint"])
        self.assertEqual(status.HTTP_409_CONFLICT, refused.status_code, refused.content)
        self.assertEqual(1, self.task.contestant_set.count())

    def test_the_flights_of_an_unticked_team_are_not_touched(self, *_args):
        other = self.make_flight(self.teams[2], 1)
        response = self.post(teams=[self.teams[0]])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(TAKEOFF, self.takeoffs()[other.pk])
        self.assertEqual([], response.data["plan"]["deletions"])

    def test_a_take_off_after_the_task_window_is_refused_by_the_landing_window_check(self, *_args):
        # Reschedule From (TAKEOFF) is before the take-off time, so it is the landing window that refuses it, not the
        # order of the two times
        response = self.post(next_takeoff_time=(FINISH + datetime.timedelta(hours=1)).isoformat())
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertTrue(any("outside the task's window" in message for message in response.data["messages"]), response.data)
        self.assertEqual(0, self.task.contestant_set.count())

    def test_the_unlocked_flight_of_a_team_with_a_locked_one_gets_the_new_time_and_no_flight_is_added(self, *_args):
        locked = self.make_flight(self.teams[0], 1, schedule_locked=True)
        sibling = self.make_flight(self.teams[0], 2)

        plan = self.post(dry_run=True).data["plan"]
        self.assertEqual([sibling.pk], [item["contestant"] for item in plan["retimed"]])
        response = self.post(fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        takeoffs = self.takeoffs()
        self.assertEqual(TAKEOFF, takeoffs[locked.pk])
        self.assertEqual(LATER, takeoffs[sibling.pk])
        self.assertEqual(2, self.task.contestant_set.filter(team=self.teams[0].team).count())

    def test_a_flight_that_changed_after_the_check_gives_a_new_plan_and_writes_nothing(self, *_args):
        from display.contestant_scheduling import schedule_contestants as sc

        flight = self.make_flight(self.teams[0], 1)
        plan = self.post(dry_run=True).data["plan"]
        original = sc._check_confirmation

        def another_organiser_first(*args, **kwargs):
            original(*args, **kwargs)
            Contestant.objects.filter(pk=flight.pk).update(takeoff_time=TAKEOFF + datetime.timedelta(minutes=20))

        with patch.object(sc, "_check_confirmation", another_organiser_first):
            response = self.post(fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual("plan_changed", response.data["code"])
        self.assertEqual(TAKEOFF + datetime.timedelta(minutes=20), self.takeoffs()[flight.pk])
        self.assertEqual(1, self.task.contestant_set.count())
        self.assertNotEqual(plan["fingerprint"], response.data["plan"]["fingerprint"])

    def test_the_preview_warns_about_a_flight_of_the_same_pilot_in_another_task_over_the_whole_window(self, *_args):
        other = NavigationTask.objects.create(
            name="Other Landing Task",
            contest=self.contest,
            route=Route.objects.create(name="Other Route", waypoints=[], takeoff_gates=[], landing_gates=[]),
            original_scorecard=Scorecard.get_originals().get(shortcut_name="Landing"),
            start_time=START,
            finish_time=FINISH,
            wind_speed=0,
            wind_direction=0,
            minutes_to_starting_point=5,
            minutes_to_landing=5,
        )
        Contestant.objects.create(
            navigation_task=other,
            team=self.teams[0].team,
            contestant_number=1,
            takeoff_time=TAKEOFF,
            tracker_start_time=START,
            finished_by_time=FINISH,
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )

        response = self.post(dry_run=True)

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("Other Landing Task" in warning for warning in response.data["warnings"]), response.data["warnings"])

        # A viewer who may not open that task is told only that there is another flight
        NavigationTask.objects.filter(pk=other.pk).update(is_public=False)
        stranger = get_user_model().objects.create(email="landing-viewer@example.com")
        assign_perm("view_contest", stranger, self.contest)
        assign_perm("change_contest", stranger, self.contest)
        other_contest = Contest.objects.create(
            name="Hidden", time_zone="Europe/Oslo", start_time=START, finish_time=FINISH, location="60.0,11.0", is_public=False
        )
        NavigationTask.objects.filter(pk=other.pk).update(contest=other_contest)
        self.client.force_login(stranger)
        restricted = self.post(dry_run=True)
        joined = " ".join(restricted.data["warnings"])
        self.assertNotIn("Other Landing Task", joined)
        self.assertIn("do not have access", joined)

    def test_a_window_changed_before_the_first_hash_is_the_window_the_run_validates_and_writes_with(self, *_args):
        from display.contestant_scheduling import schedule_contestants as sc

        original = sc._inputs_hash
        changed = []

        def window_moves_just_before_the_hash(navigation_task, *args, **kwargs):
            if not changed:
                changed.append(True)
                NavigationTask.objects.filter(pk=navigation_task.pk).update(
                    start_time=LATER + datetime.timedelta(minutes=1)
                )
            return original(navigation_task, *args, **kwargs)

        with patch.object(sc, "_inputs_hash", window_moves_just_before_the_hash):
            response = self.post(teams=[self.teams[0]])

        # The take-off (LATER) is before the new window: nothing is saved outside the current window
        self.assertNotEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(0, self.task.contestant_set.count())
