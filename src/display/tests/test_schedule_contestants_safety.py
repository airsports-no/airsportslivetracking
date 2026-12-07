"""
What protects data and pilots in a scheduling run (NavigationTaskViewSet.schedule_contestants): the preview (dry run) and the
confirmation of what would be deleted, flights the pilots booked themselves, flights that have flown, numbers that stay,
earlier flights that still count for switch times, a flight's own values, and the one tracking window for every way of
making a flight. Nothing here flies or waits for the clock: every flight is in the future of a fixed date.
"""

import datetime
import math
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APITestCase

from display.contestant_scheduling.schedule_contestants import _flight_minutes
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
    ScoreLogEntry,
    Team,
)
from display.services import tracking_window
from display.services.self_registration import create_self_managed_contestant
from utilities.mock_utilities import TraccarMock

UTC = datetime.timezone.utc
TASK_START = datetime.datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
TASK_FINISH = datetime.datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
FIRST = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def minutes(n):
    return datetime.timedelta(minutes=n)


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class SchedulingSafetyBase(APITestCase):
    def setUp(self):
        create_scorecards()
        self.user = get_user_model().objects.create(email="owner@example.com")
        self.client.force_login(self.user)
        self.contest = Contest.objects.create(
            name="Safety Contest",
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
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Safety", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        self.navigation_task = NavigationTask.create(
            name="Safety Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=TASK_START.isoformat(),
            finish_time=TASK_FINISH.isoformat(),
        )
        self.teams = [self.make_team(i) for i in range(1, 4)]
        self.url = reverse(
            "navigationtasks-schedule-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

    def make_team(self, index, air_speed=70):
        person = Person.objects.create(
            first_name=f"Pilot{index}", last_name=f"Name{index}", email=f"pilot{index}@example.com"
        )
        team = Team.objects.create(
            crew=Crew.objects.create(member1=person), aeroplane=Aeroplane.objects.create(registration=f"LN-S{index}")
        )
        return ContestTeam.objects.create(contest=self.contest, team=team, air_speed=air_speed)

    def make_flight(self, contest_team, takeoff, number, **fields):
        values = dict(
            navigation_task=self.navigation_task,
            team=contest_team.team,
            contestant_number=number,
            takeoff_time=takeoff,
            tracker_start_time=takeoff - minutes(15),
            finished_by_time=takeoff + minutes(120),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
            tracking_device=contest_team.tracking_device,
            tracker_device_id=contest_team.tracker_device_id,
        )
        values.update(fields)
        return Contestant.objects.create(**values)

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

    def preview(self, **overrides):
        response = self.post(dry_run=True, **overrides)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        return response.data["plan"]

    def confirmed_run(self, **overrides):
        plan = self.preview(**overrides)
        return self.post(fingerprint=plan["fingerprint"], **overrides)

    def snapshot(self):
        return sorted(
            self.navigation_task.contestant_set.values_list("pk", "contestant_number", "takeoff_time", "air_speed")
        )


class TestPreviewAndConfirmation(SchedulingSafetyBase):
    def test_a_preview_writes_nothing_and_lists_what_the_run_would_do(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        before = self.snapshot()
        self.navigation_task.refresh_from_db()
        remembered = self.navigation_task.schedule_start_time

        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk], next_takeoff_time=(FIRST + minutes(60)).isoformat())

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual("preview", response.data["status"])
        plan = response.data["plan"]
        self.assertEqual(2, len(plan["deletions"]))
        self.assertEqual({"team_unticked"}, {item["reason"] for item in plan["deletions"]})
        self.assertEqual(["Pilot2 Name2", "Pilot3 Name3"], sorted(item["label"][:12] for item in plan["deletions"]))
        self.assertEqual(1, len(plan["retimed"]))
        self.assertEqual([], plan["created"])
        self.assertTrue(plan["needs_confirmation"])
        self.assertEqual(before, self.snapshot())
        self.navigation_task.refresh_from_db()
        self.assertEqual(remembered, self.navigation_task.schedule_start_time)

    def test_pressing_none_then_run_lists_every_flight_and_deletes_nothing_without_confirmation(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)

        refused = self.post(contest_teams=[])

        self.assertEqual(status.HTTP_409_CONFLICT, refused.status_code, refused.content)
        self.assertEqual("plan_changed", refused.data["code"])
        self.assertEqual(3, self.navigation_task.contestant_set.count())

        plan = self.preview(contest_teams=[])
        self.assertEqual(3, len(plan["deletions"]))
        response = self.post(contest_teams=[], fingerprint=plan["fingerprint"])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(0, self.navigation_task.contestant_set.count())

    def test_a_confirmation_for_another_selection_is_refused(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        plan = self.preview(contest_teams=[self.teams[0].pk, self.teams[1].pk])

        refused = self.post(contest_teams=[self.teams[0].pk], fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, refused.status_code, refused.content)
        self.assertEqual(3, self.navigation_task.contestant_set.count())

    def test_a_flight_added_after_the_check_is_not_deleted_by_a_confirmation_that_did_not_list_it(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        plan = self.preview(contest_teams=[self.teams[0].pk])
        extra = self.make_flight(self.teams[1], FIRST + minutes(300), 9)

        refused = self.post(contest_teams=[self.teams[0].pk], fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, refused.status_code, refused.content)
        self.assertTrue(Contestant.objects.filter(pk=extra.pk).exists())

    def test_a_run_that_only_creates_flights_needs_no_confirmation(self, *_args):
        plan = self.preview()
        self.assertFalse(plan["needs_confirmation"])
        self.assertEqual(3, len(plan["created"]))
        response = self.post()
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(3, self.navigation_task.contestant_set.count())

    def test_the_preview_and_the_run_agree(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        overrides = {"contest_teams": [self.teams[0].pk, self.teams[1].pk], "next_takeoff_time": (FIRST + minutes(40)).isoformat()}
        plan = self.preview(**overrides)
        self.assertEqual(status.HTTP_200_OK, self.post(fingerprint=plan["fingerprint"], **overrides).status_code)

        for item in plan["retimed"]:
            flight = Contestant.objects.get(pk=item["contestant"])
            self.assertEqual(datetime.datetime.fromisoformat(item["new_takeoff_time"]), flight.takeoff_time)
        self.assertEqual(1, len(plan["deletions"]))
        for item in plan["deletions"]:
            self.assertFalse(Contestant.objects.filter(pk=item["contestant"]).exists())

    def test_an_extra_flight_of_a_ticked_team_is_listed_with_its_reason(self, *_args):
        self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        self.make_flight(self.teams[0], FIRST + minutes(300), 2)

        plan = self.preview(contest_teams=[self.teams[0].pk])

        self.assertEqual(["extra_flight"], [item["reason"] for item in plan["deletions"]])
        self.assertEqual(2, plan["deletions"][0]["contestant_number"])


class TestOneSearchForACheckAndItsRun(SchedulingSafetyBase):
    def test_the_run_after_a_check_applies_the_checked_times_without_searching_again(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        plan = self.preview(contest_teams=[self.teams[0].pk, self.teams[1].pk], next_takeoff_time=(FIRST + minutes(40)).isoformat())

        with patch("display.contestant_scheduling.schedule_contestants.Solver", side_effect=AssertionError("searched again")):
            response = self.post(
                contest_teams=[self.teams[0].pk, self.teams[1].pk],
                next_takeoff_time=(FIRST + minutes(40)).isoformat(),
                fingerprint=plan["fingerprint"],
            )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        for item in plan["retimed"]:
            self.assertEqual(
                datetime.datetime.fromisoformat(item["new_takeoff_time"]),
                Contestant.objects.get(pk=item["contestant"]).takeoff_time,
            )

    def test_a_change_between_the_check_and_the_run_is_searched_again(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        plan = self.preview(next_takeoff_time=(FIRST + minutes(40)).isoformat())
        # Another setting is another problem: the stored answer is not used
        with patch("display.contestant_scheduling.schedule_contestants.Solver", side_effect=AssertionError("searched")):
            response = self.post(
                next_takeoff_time=(FIRST + minutes(40)).isoformat(),
                minutes_between_contestants_at_start=9,
                fingerprint=plan["fingerprint"],
            )
        # The solver was called (the stand-in refuses), so the stored answer was not used
        self.assertEqual(status.HTTP_500_INTERNAL_SERVER_ERROR, response.status_code)


class TestHasFlownIsOnTheTaskData(SchedulingSafetyBase):
    def detail(self):
        url = reverse("navigationtasks-detail", kwargs={"contest_pk": self.contest.pk, "pk": self.navigation_task.pk})
        return self.client.get(url).json()

    def test_a_flight_with_a_score_or_an_uploaded_track_is_marked(self, *_args):
        scored = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        ScoreLogEntry.objects.create(contestant=scored, time=FIRST + minutes(20), points=10)
        started = self.make_flight(self.teams[1], FIRST + minutes(60), 2)
        track = started.contestanttrack
        track.calculator_started = True
        track.save()
        idle = self.make_flight(self.teams[2], FIRST + minutes(120), 3)

        flown = {c["id"]: c["has_flown"] for c in self.detail()["contestant_set"]}

        self.assertEqual({scored.pk: True, started.pk: True, idle.pk: False}, flown)

    def test_it_costs_the_same_number_of_queries_for_a_few_flights_as_for_many(self, *_args):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        with CaptureQueriesContext(connection) as few:
            self.detail()
        for number in range(2, 8):
            self.make_flight(self.teams[number % 3], FIRST + minutes(200 + 5 * number), number)
        with CaptureQueriesContext(connection) as many:
            self.detail()
        flown_queries = lambda captured: [q for q in captured.captured_queries if "scorelogentry" in q["sql"].lower()]  # noqa: E731
        self.assertEqual(len(flown_queries(few)), len(flown_queries(many)))

    def test_the_preview_says_which_flights_have_flown_and_are_left_alone(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        ScoreLogEntry.objects.create(contestant=flight, time=FIRST + minutes(20), points=10)

        plan = self.preview(contest_teams=[self.teams[1].pk])

        self.assertEqual([flight.pk], [item["contestant"] for item in plan["kept_flown"]])


class TestQuickAddIsDeliberate(SchedulingSafetyBase):
    def test_a_quick_add_flight_is_locked_and_survives_a_run_of_its_team(self, *_args):
        starting_point = FIRST + minutes(200)
        quick_url = reverse(
            "navigationtasks-quick-add-contestant", kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id}
        )
        response = self.client.post(
            quick_url, {"contest_team": self.teams[0].pk, "starting_point_time": starting_point.isoformat()}, format="json"
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        added = Contestant.objects.get(pk=response.data["id"])
        self.assertTrue(added.schedule_locked)

        plan = self.preview(contest_teams=[self.teams[0].pk])

        self.assertEqual([], plan["deletions"])
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)
        self.assertEqual(starting_point - minutes(5), Contestant.objects.get(pk=added.pk).takeoff_time)


class TestFlightsThatAreProtected(SchedulingSafetyBase):
    def test_a_flight_the_pilot_booked_is_kept_and_is_a_constraint(self, *_args):
        booked = create_self_managed_contestant(
            self.navigation_task, self.teams[0], FIRST + minutes(40), adaptive_start=False, wind_speed=0, wind_direction=0
        )
        self.assertTrue(booked.self_registered)
        before = Contestant.objects.get(pk=booked.pk).takeoff_time

        plan = self.preview(contest_teams=[self.teams[1].pk])

        self.assertEqual([], plan["deletions"])
        self.assertEqual([booked.pk], [item["contestant"] for item in plan["kept_self_booked"]])
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[1].pk]).status_code)
        self.assertEqual(before, Contestant.objects.get(pk=booked.pk).takeoff_time)

    def test_a_ticked_team_keeps_its_booked_flight_and_still_gets_its_own(self, *_args):
        booked = create_self_managed_contestant(
            self.navigation_task, self.teams[0], FIRST + minutes(300), adaptive_start=False, wind_speed=0, wind_direction=0
        )

        response = self.post(contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(2, self.navigation_task.contestant_set.filter(team=self.teams[0].team).count())
        self.assertTrue(Contestant.objects.filter(pk=booked.pk).exists())

    def test_the_box_includes_flights_the_pilots_booked_themselves(self, *_args):
        booked = create_self_managed_contestant(
            self.navigation_task, self.teams[0], FIRST + minutes(40), adaptive_start=False, wind_speed=0, wind_direction=0
        )

        plan = self.preview(contest_teams=[self.teams[1].pk], include_self_booked=True)

        self.assertEqual([booked.pk], [item["contestant"] for item in plan["deletions"]])
        self.assertEqual([], plan["kept_self_booked"])

    def test_a_flight_that_has_started_is_never_deleted_or_moved(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        track = flight.contestanttrack
        track.calculator_started = True
        track.save()

        plan = self.preview(contest_teams=[self.teams[1].pk], include_self_booked=True)

        self.assertEqual([], plan["deletions"])
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[1].pk]).status_code)
        self.assertEqual(FIRST + minutes(10), Contestant.objects.get(pk=flight.pk).takeoff_time)

    def test_a_flight_with_a_score_is_never_deleted_or_moved(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        ScoreLogEntry.objects.create(contestant=flight, time=FIRST + minutes(20), points=10)

        plan = self.preview(contest_teams=[self.teams[0].pk, self.teams[1].pk])

        self.assertEqual([], plan["deletions"])
        self.assertEqual([], plan["retimed"])
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)
        self.assertEqual(FIRST + minutes(10), Contestant.objects.get(pk=flight.pk).takeoff_time)
        self.assertEqual(1, self.navigation_task.contestant_set.filter(team=self.teams[0].team).count())

    def test_a_flight_with_a_calculator_that_started_blocks_its_own_resources(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        track = flight.contestanttrack
        track.calculator_started = True
        track.save()
        # Same aircraft, different team: the aircraft is busy
        other = Team.objects.create(crew=Crew.objects.create(member1=Person.objects.create(first_name="Other", last_name="Pilot", email="o@example.com")), aeroplane=flight.team.aeroplane)
        contest_team = ContestTeam.objects.create(contest=self.contest, team=other, air_speed=70)

        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[contest_team.pk]).status_code)

        new = self.navigation_task.contestant_set.get(team=other)
        duration = minutes(_flight_minutes(self.navigation_task, 70, 0, 0, 5, {}))
        self.assertGreaterEqual(new.takeoff_time, FIRST + minutes(10) + duration + minutes(30))


class TestNumbersAndStability(SchedulingSafetyBase):
    def test_a_re_run_with_nothing_changed_changes_nothing(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        before = self.snapshot()

        self.assertEqual(status.HTTP_200_OK, self.confirmed_run().status_code)

        self.assertEqual(before, self.snapshot())

    def test_the_same_input_gives_the_same_flights_and_numbers(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        first = [(c.team_id, c.contestant_number, c.takeoff_time) for c in self.navigation_task.contestant_set.all()]
        self.navigation_task.contestant_set.all().delete()

        self.assertEqual(status.HTTP_200_OK, self.post().status_code)

        second = [(c.team_id, c.contestant_number, c.takeoff_time) for c in self.navigation_task.contestant_set.all()]
        self.assertEqual(first, second)

    def test_adding_a_team_moves_nobody_and_numbers_the_new_flight_next(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk, self.teams[1].pk]).status_code)
        before = self.snapshot()

        response = self.confirmed_run()

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        after = self.snapshot()
        self.assertEqual(before, [row for row in after if row[0] in {r[0] for r in before}])
        new = self.navigation_task.contestant_set.get(team=self.teams[2].team)
        self.assertEqual(3, new.contestant_number)

    def test_a_first_run_puts_the_slowest_aircraft_first(self, *_args):
        for team, speed in zip(self.teams, (110, 60, 85)):
            team.air_speed = speed
            team.save()

        self.assertEqual(status.HTTP_200_OK, self.post().status_code)

        order = [c.team_id for c in self.navigation_task.contestant_set.order_by("takeoff_time")]
        self.assertEqual([self.teams[1].team_id, self.teams[2].team_id, self.teams[0].team_id], order)
        self.assertEqual([1, 2, 3], [c.contestant_number for c in self.navigation_task.contestant_set.order_by("takeoff_time")])

    def test_a_re_timed_flight_keeps_its_number_and_a_new_one_takes_the_lowest_free(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(200), 7)

        response = self.confirmed_run(contest_teams=[self.teams[0].pk, self.teams[1].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(7, flight.contestant_number)
        self.assertEqual(1, self.navigation_task.contestant_set.get(team=self.teams[1].team).contestant_number)


class TestEarlierFlightsCount(SchedulingSafetyBase):
    def test_an_aircraft_that_landed_just_before_reschedule_from_is_not_given_a_take_off_inside_its_switch_time(self, *_args):
        duration = minutes(_flight_minutes(self.navigation_task, 70, 0, 0, 5, {}))
        landing = FIRST - minutes(5)  # lands 09:55; Reschedule From is 10:00; the aircraft switch time is 30
        takeoff = landing - duration
        self.make_flight(self.teams[0], takeoff, 1, finished_by_time=FIRST - minutes(1))
        other_crew = Team.objects.create(
            crew=Crew.objects.create(member1=Person.objects.create(first_name="Fresh", last_name="Crew", email="fresh@example.com")),
            aeroplane=self.teams[0].team.aeroplane,
        )
        same_aircraft = ContestTeam.objects.create(contest=self.contest, team=other_crew, air_speed=70)

        response = self.post(contest_teams=[same_aircraft.pk, self.teams[1].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertGreaterEqual(
            self.navigation_task.contestant_set.get(team=other_crew).takeoff_time, landing + minutes(30)
        )
        # Another aircraft is free to go at once
        self.assertEqual(FIRST, self.navigation_task.contestant_set.get(team=self.teams[1].team).takeoff_time)

    def test_a_flight_that_landed_long_ago_does_not_hold_anybody_back(self, *_args):
        self.make_flight(self.teams[0], FIRST - minutes(600), 1, finished_by_time=FIRST - minutes(400))

        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)

        new = self.navigation_task.contestant_set.get(contestant_number=2)
        self.assertEqual(FIRST, new.takeoff_time)


class TestAFlightsOwnValues(SchedulingSafetyBase):
    def test_a_re_timed_flight_keeps_its_own_speed_wind_and_minutes_to_the_starting_point(self, *_args):
        flight = self.make_flight(
            self.teams[0],
            FIRST + minutes(200),
            1,
            air_speed=60,
            wind_speed=8,
            wind_direction=90,
            minutes_to_starting_point=9,
        )

        response = self.confirmed_run(contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual((60, 8, 90, 9), (flight.air_speed, flight.wind_speed, flight.wind_direction, flight.minutes_to_starting_point))
        self.assertEqual(FIRST, flight.takeoff_time)
        # The tracking window is made for that flight's own duration
        own = _flight_minutes(self.navigation_task, 60, 8, 90, 9, {})
        self.assertEqual(
            tracking_window.finished_by_time(FIRST + datetime.timedelta(minutes=math.ceil(own))),
            flight.finished_by_time,
        )

    def test_a_flight_keeps_its_own_tracker(self, *_args):
        flight = self.make_flight(
            self.teams[0], FIRST + minutes(200), 1, tracking_device="device", tracker_device_id="MY-OWN-TRACKER"
        )

        self.assertEqual(status.HTTP_200_OK, self.confirmed_run(contest_teams=[self.teams[0].pk]).status_code)

        flight.refresh_from_db()
        self.assertEqual("MY-OWN-TRACKER", flight.tracker_device_id)
        self.assertEqual("device", flight.tracking_device)

    def test_values_the_scheduler_cannot_use_are_replaced_and_said_so(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(200), 1)
        # Not possible through the model any more (it cannot plan such a flight), but old rows can have it
        Contestant.objects.filter(pk=flight.pk).update(air_speed=30, wind_speed=40)

        response = self.confirmed_run(contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(70, flight.air_speed)
        self.assertTrue(any("could not use" in note for note in response.data["notes"]), response.data["notes"])


class TestOneTrackingWindow(SchedulingSafetyBase):
    def test_the_scheduler_quick_add_and_self_booking_make_the_same_window_for_the_same_take_off(self, *_args):
        takeoff = FIRST + minutes(120)
        starting_point = takeoff + minutes(self.navigation_task.minutes_to_starting_point)

        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk], next_takeoff_time=takeoff.isoformat(), first_takeoff_time=takeoff.isoformat()).status_code)
        scheduled = self.navigation_task.contestant_set.get(team=self.teams[0].team)

        quick_url = reverse(
            "navigationtasks-quick-add-contestant", kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id}
        )
        response = self.client.post(
            quick_url, {"contest_team": self.teams[1].pk, "starting_point_time": starting_point.isoformat()}, format="json"
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code, response.content)
        quick = Contestant.objects.get(pk=response.data["id"])
        booked = create_self_managed_contestant(
            self.navigation_task, self.teams[2], starting_point, adaptive_start=False, wind_speed=0, wind_direction=0
        )

        for flight in (scheduled, quick, booked):
            with self.subTest(flight=flight.pk):
                self.assertEqual(takeoff, flight.takeoff_time)
                self.assertEqual(takeoff - minutes(tracking_window.DEFAULT_TRACKER_LEAD_MINUTES), flight.tracker_start_time)
                margin = flight.finished_by_time - flight.landing_time
                # the scheduler rounds the flight up to a whole minute
                self.assertGreaterEqual(margin, minutes(tracking_window.FINISH_MARGIN_MINUTES))
                self.assertLess(margin, minutes(tracking_window.FINISH_MARGIN_MINUTES + 1))


class TestAMovedFlightIsShownAsMoved(SchedulingSafetyBase):
    """The response to a change on the timeline must carry the new landing and gate times, as a fresh read does."""

    def detail_url(self, contestant):
        return reverse(
            "contestants-detail",
            kwargs={"contest_pk": self.contest.pk, "navigationtask_pk": self.navigation_task.pk, "pk": contestant.pk},
        )

    @staticmethod
    def parse(value):
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))

    def test_the_response_of_a_drag_matches_a_fresh_read(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)
        flight = self.navigation_task.contestant_set.get()
        old_landing = flight.landing_time
        shift = minutes(37)

        response = self.client.patch(
            self.detail_url(flight),
            {
                "takeoff_time": (flight.takeoff_time + shift).isoformat(),
                "tracker_start_time": (flight.tracker_start_time + shift).isoformat(),
                "finished_by_time": (flight.finished_by_time + shift).isoformat(),
            },
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        fresh = self.client.get(self.detail_url(flight)).json()
        moved = response.json()
        self.assertEqual(fresh["landing_time"], moved["landing_time"])
        self.assertEqual(fresh["gate_times"], moved["gate_times"])
        self.assertEqual(fresh["takeoff_time"], moved["takeoff_time"])
        self.assertEqual(old_landing + shift, self.parse(moved["landing_time"]))
        self.assertEqual({k: v for k, v in fresh.items() if moved.get(k) != v}, {})

    def test_the_response_of_a_drag_matches_a_fresh_read_in_a_plain_task(self, *_args):
        # A task without a subtype, as the older ones are: nothing is declared, so nothing was recompiled
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)
        NavigationTask.objects.filter(pk=self.navigation_task.pk).update(task_subtype="")
        flight = self.navigation_task.contestant_set.get()
        old_landing = flight.landing_time
        shift = minutes(37)

        response = self.client.patch(
            self.detail_url(flight),
            {
                "takeoff_time": (flight.takeoff_time + shift).isoformat(),
                "tracker_start_time": (flight.tracker_start_time + shift).isoformat(),
                "finished_by_time": (flight.finished_by_time + shift).isoformat(),
            },
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        fresh = self.client.get(self.detail_url(flight)).json()
        moved = response.json()
        self.assertEqual(fresh["landing_time"], moved["landing_time"])
        self.assertEqual(fresh["gate_times"], moved["gate_times"])
        self.assertEqual(old_landing + shift, self.parse(moved["landing_time"]))
        self.assertEqual({k: v for k, v in fresh.items() if moved.get(k) != v}, {})

    def test_the_response_of_a_change_of_wind_matches_a_fresh_read(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post(contest_teams=[self.teams[0].pk]).status_code)
        flight = self.navigation_task.contestant_set.get()
        old_landing = flight.landing_time

        response = self.client.patch(self.detail_url(flight), {"wind_speed": 12, "wind_direction": 100}, format="json")

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        fresh = self.client.get(self.detail_url(flight)).json()
        self.assertEqual(fresh["gate_times"], response.json()["gate_times"])
        self.assertEqual(fresh["landing_time"], response.json()["landing_time"])
        self.assertNotEqual(old_landing, self.parse(fresh["landing_time"]))
