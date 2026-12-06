"""
HTTP tests of NavigationTaskViewSet.schedule_contestants (the contestant scheduling tool): validated inputs, the
reasons a refusal gives, the temporary contestant numbers, the schedule_start_time default, and the warnings.
Nothing here flies or waits for the clock: every flight is in the future of a fixed date.
"""

import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from guardian.shortcuts import assign_perm
from ortools.sat.python import cp_model
from rest_framework import status
from rest_framework.test import APITestCase

from display.contestant_scheduling.schedule_contestants import run_schedule
from display.default_scorecards.create_scorecards import create_scorecards
from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    ContestTeam,
    Contestant,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Team,
)
from utilities.mock_utilities import TraccarMock

UTC = datetime.timezone.utc
TASK_START = datetime.datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
TASK_FINISH = datetime.datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
FIRST = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
TEMPORARY_NUMBER_BASE = 10001


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestScheduleContestantsEndpoint(APITestCase):
    def setUp(self):
        create_scorecards()
        self.user = get_user_model().objects.create(email="owner@example.com")
        self.client.force_login(self.user)
        self.contest = Contest.objects.create(
            name="Scheduling Contest",
            time_zone="Europe/Oslo",
            start_time=TASK_START,
            finish_time=TASK_FINISH,
            location="60.0,11.0",
        )
        self.contest.make_public()
        self.contest.created_by = self.user
        self.contest.save(update_fields=["created_by"])
        assign_perm("view_contest", self.user, self.contest)
        assign_perm("change_contest", self.user, self.contest)
        self.scorecard = get_default_scorecard()
        self.navigation_task = self.make_task("Scheduling Task", TASK_START, TASK_FINISH)
        self.teams = [self.make_team(i) for i in range(1, 4)]
        self.url = reverse(
            "navigationtasks-schedule-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

    # -- helpers ---------------------------------------------------------------------------------------------------

    def make_task(self, name, start, finish):
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv(name, file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        return NavigationTask.create(
            name=name,
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=start.isoformat(),
            finish_time=finish.isoformat(),
        )

    def make_team(self, index, aircraft=None, person=None, copilot=None):
        person = person or Person.objects.create(
            first_name=f"Pilot{index}", last_name=f"Name{index}", email=f"pilot{index}@example.com"
        )
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person, member2=copilot),
            aeroplane=aircraft or Aeroplane.objects.create(registration=f"LN-S{index}"),
        )
        return ContestTeam.objects.create(contest=self.contest, team=team, air_speed=70)

    def make_contestant(self, contest_team, takeoff, number, task=None, locked=False, duration_minutes=120):
        return Contestant.objects.create(
            navigation_task=task or self.navigation_task,
            team=contest_team.team,
            contestant_number=number,
            schedule_locked=locked,
            takeoff_time=takeoff,
            tracker_start_time=takeoff - datetime.timedelta(minutes=15),
            finished_by_time=takeoff + datetime.timedelta(minutes=duration_minutes),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
            tracking_device=contest_team.tracking_device,
            tracker_device_id=contest_team.tracker_device_id,
        )

    def payload(self, **overrides):
        data = {
            "contest_teams": [ct.pk for ct in self.teams],
            "first_takeoff_time": FIRST.isoformat(),
            "next_takeoff_time": FIRST.isoformat(),
            "minutes_between_contestants_at_start": 5,
            "minutes_between_contestants_at_finish": 2,
            "minutes_for_aircraft_switch": 30,
            "minutes_for_tracker_switch": 15,
            "minutes_for_crew_switch": 15,
            "tracker_lead_time_minutes": 15,
        }
        data.update(overrides)
        return data

    def post(self, **overrides):
        return self.client.post(self.url, self.payload(**overrides), format="json")

    def assert_no_temporary_numbers(self):
        numbers = list(self.navigation_task.contestant_set.values_list("contestant_number", flat=True))
        self.assertTrue(all(n < TEMPORARY_NUMBER_BASE for n in numbers), numbers)

    # -- success ---------------------------------------------------------------------------------------------------

    def test_success_creates_numbered_flights_and_remembers_reschedule_from(self, *_args):
        response = self.post()

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual("success", response.data["status"])
        self.assertEqual([], response.data["warnings"])
        self.assertEqual(
            [1, 2, 3], sorted(self.navigation_task.contestant_set.values_list("contestant_number", flat=True))
        )
        self.assert_no_temporary_numbers()
        self.navigation_task.refresh_from_db()
        self.assertEqual(FIRST, self.navigation_task.schedule_start_time)

    def test_an_old_client_sending_optimise_is_accepted(self, *_args):
        response = self.post(optimise=True)

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(3, self.navigation_task.contestant_set.count())

    def test_running_twice_leaves_no_temporary_numbers(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)

        self.assertEqual(3, self.navigation_task.contestant_set.count())
        self.assert_no_temporary_numbers()

    # -- validation ------------------------------------------------------------------------------------------------

    def test_each_invalid_input_is_a_400_naming_its_field_and_writes_nothing(self, *_args):
        cases = [
            ("first_takeoff_time", {"first_takeoff_time": ""}),
            ("first_takeoff_time", {"first_takeoff_time": "not a time"}),
            ("first_takeoff_time", {"first_takeoff_time": "0026-12-20T10:00:00Z"}),
            ("next_takeoff_time", {"next_takeoff_time": ""}),
            ("next_takeoff_time", {"next_takeoff_time": (FIRST - datetime.timedelta(hours=1)).isoformat()}),
            ("minutes_between_contestants_at_start", {"minutes_between_contestants_at_start": 0}),
            ("minutes_between_contestants_at_start", {"minutes_between_contestants_at_start": 7.5}),
            ("minutes_between_contestants_at_start", {"minutes_between_contestants_at_start": ""}),
            ("minutes_between_contestants_at_start", {"minutes_between_contestants_at_start": 100000}),
            ("minutes_between_contestants_at_finish", {"minutes_between_contestants_at_finish": 0}),
            ("minutes_for_aircraft_switch", {"minutes_for_aircraft_switch": -1}),
            ("minutes_for_tracker_switch", {"minutes_for_tracker_switch": -1}),
            ("minutes_for_crew_switch", {"minutes_for_crew_switch": None}),
            ("tracker_lead_time_minutes", {"tracker_lead_time_minutes": -5}),
            ("tracker_lead_time_minutes", {"minutes_for_tracker_switch": 10, "tracker_lead_time_minutes": 15}),
        ]
        for field, overrides in cases:
            with self.subTest(field=field, overrides=overrides):
                response = self.post(**overrides)

                self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
                self.assertIn(field, response.data)
                self.assertEqual(0, self.navigation_task.contestant_set.count())
                self.navigation_task.refresh_from_db()
                self.assertIsNone(self.navigation_task.schedule_start_time)

    def test_a_missing_time_is_a_400_on_that_field(self, *_args):
        data = self.payload()
        del data["first_takeoff_time"]
        response = self.client.post(self.url, data, format="json")

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn("first_takeoff_time", response.data)

    def test_tracker_lead_time_equal_to_the_tracker_switch_time_is_accepted(self, *_args):
        response = self.post(minutes_for_tracker_switch=15, tracker_lead_time_minutes=15)

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)

    def test_the_lead_time_message_says_at_most(self, *_args):
        response = self.post(minutes_for_tracker_switch=10, tracker_lead_time_minutes=15)

        self.assertIn("at most", response.data["tracker_lead_time_minutes"][0])

    def test_a_django_validation_error_deeper_down_is_a_400_with_its_message(self, *_args):
        with patch("display.viewsets.run_schedule", side_effect=DjangoValidationError("The rule says no.")):
            response = self.post()

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(["The rule says no."], response.data["messages"])

    def test_the_service_itself_refuses_a_lead_time_above_the_switch_time(self, *_args):
        with self.assertRaisesMessage(DjangoValidationError, "must be at most the tracker switch time"):
            run_schedule(self.navigation_task, [ct.pk for ct in self.teams], FIRST, 20, 30, 10, 5, 2, 15)

    # -- refusals --------------------------------------------------------------------------------------------------

    def test_a_refusal_names_the_clashing_locked_flights_and_does_not_move_reschedule_from(self, *_args):
        self.navigation_task.schedule_start_time = FIRST - datetime.timedelta(hours=1)
        self.navigation_task.save(update_fields=["schedule_start_time"])
        self.make_contestant(self.teams[0], FIRST + datetime.timedelta(hours=1), 3, locked=True)
        self.make_contestant(self.teams[1], FIRST + datetime.timedelta(hours=1, minutes=2), 7, locked=True)
        third = self.make_team(9)

        response = self.post(contest_teams=[third.pk])

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        joined = " ".join(response.data["messages"])
        self.assertIn(
            "Pilot1 Name1 (#3) and Pilot2 Name2 (#7) are both locked and take off 2 minutes apart; "
            "the start interval is 5 minutes.",
            joined,
        )
        self.assertNotIn("INFEASIBLE", joined)
        self.navigation_task.refresh_from_db()
        self.assertEqual(FIRST - datetime.timedelta(hours=1), self.navigation_task.schedule_start_time)

    def test_running_out_of_time_is_not_reported_as_a_clash_of_locked_flights(self, *_args):
        with patch(
            "display.contestant_scheduling.contestant_scheduler.cp_model.CpSolver.Solve", return_value=cp_model.UNKNOWN
        ):
            response = self.post()

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        joined = " ".join(response.data["messages"])
        self.assertIn("No schedule was found in the", joined)
        self.assertIn("seconds allowed", joined)
        self.assertNotIn("locked", joined)
        self.assertEqual(0, self.navigation_task.contestant_set.count())

    # -- takeoff before reschedule-from, temporary numbers ---------------------------------------------------------

    def test_a_takeoff_before_reschedule_from_leaves_no_temporary_numbers(self, *_args):
        """The API refuses it; the service (which other code can call) must still never strand temporary numbers."""
        self.navigation_task.refresh_from_db()
        result = run_schedule(
            self.navigation_task,
            [ct.pk for ct in self.teams],
            FIRST,
            15,
            30,
            15,
            5,
            2,
            15,
            next_takeoff_time=FIRST - datetime.timedelta(hours=10),
        )

        self.assertTrue(result.success, result.messages)
        self.assertEqual(3, self.navigation_task.contestant_set.count())
        self.assert_no_temporary_numbers()

    # -- warnings --------------------------------------------------------------------------------------------------

    def test_a_flight_that_lands_after_the_task_finish_time_is_warned_about(self, *_args):
        self.navigation_task.finish_time = FIRST + datetime.timedelta(minutes=20)
        self.navigation_task.save(update_fields=["finish_time"])

        response = self.post()

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        warnings = response.data["warnings"]
        self.assertIn("scheduled to land after the task's finish time", warnings[0])
        self.assertTrue(any(" lands at " in w and w.endswith(" late.") for w in warnings[1:]), warnings)
        self.assertEqual(3, self.navigation_task.contestant_set.count())

    def test_no_finish_time_warning_when_everything_lands_in_time(self, *_args):
        response = self.post()

        self.assertFalse(any("finish time" in w for w in response.data["warnings"]), response.data["warnings"])

    def test_warnings_are_about_other_tasks_only(self, *_args):
        # Two flights of this task share an aircraft; the solver separates them and that is not a warning.
        shared_aircraft = self.teams[0].team.aeroplane
        same_aircraft_team = self.make_team(8, aircraft=shared_aircraft)
        # Another task uses the aircraft of team 1 at the same time: that is a real conflict.
        other_task = self.make_task("Other Task", TASK_START, TASK_FINISH)
        other_team = self.make_team(7, aircraft=self.teams[1].team.aeroplane)
        self.make_contestant(other_team, FIRST + datetime.timedelta(minutes=10), 1, task=other_task)

        response = self.post(contest_teams=[self.teams[0].pk, self.teams[1].pk, same_aircraft_team.pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        warnings = response.data["warnings"]
        self.assertEqual(1, len(warnings), warnings)
        self.assertIn('the task "Other Task" of the contest "Scheduling Contest"', warnings[0])
        self.assertIn("the aircraft LN-S2", warnings[0])
        self.assertNotIn("10001", " ".join(warnings))
        self.assertNotIn("Scheduling Task", " ".join(warnings))

    def test_each_kind_of_conflict_keeps_its_own_interval(self, *_args):
        other_task = self.make_task("Other Task", TASK_START, TASK_FINISH)
        # The aircraft of team 2 is used early by one flight of the other task, its pilot later by another.
        aircraft_team = self.make_team(7, aircraft=self.teams[1].team.aeroplane)
        pilot_team = self.make_team(6, copilot=self.teams[1].team.crew.member1)
        self.make_contestant(
            aircraft_team, FIRST + datetime.timedelta(minutes=10), 1, task=other_task, duration_minutes=20
        )
        self.make_contestant(
            pilot_team, FIRST + datetime.timedelta(minutes=60), 2, task=other_task, duration_minutes=10
        )

        response = self.post(contest_teams=[self.teams[1].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        (warning,) = response.data["warnings"]
        # Europe/Oslo is UTC+1 in December.
        self.assertIn("the aircraft LN-S2 between 10:55 and 11:30", warning)
        self.assertIn("the pilot Pilot2 Name2 between 11:45 and 12:10", warning)
