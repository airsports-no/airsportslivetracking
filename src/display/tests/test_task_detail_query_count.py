"""
The task detail (the scheduling page, the task page) answers in a fixed number of queries whatever the number of flights:
the overlap warnings and the overlapping tasks of every flight are worked out for all of them together, and the answer
is the same as when each flight asks for its own.
"""

import collections
import datetime
import re
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from display.models import Aeroplane, Contest, Contestant, EditableRoute, NavigationTask, Team
from display.tests import test_schedule_contestants_safety as base

minutes = base.minutes
FIRST = base.FIRST


class QueryBase(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.detail_url = reverse(
            "navigationtasks-detail", kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id}
        )
        self.next_index = 10

    def add_flights(self, count, shared_aircraft=None):
        for i in range(count):
            self.next_index += 1
            ct = self.make_team(self.next_index)
            if shared_aircraft is not None:
                Team.objects.filter(pk=ct.team.pk).update(aeroplane=shared_aircraft)
                ct.team.refresh_from_db()
            self.make_flight(ct, FIRST + minutes(10 * self.next_index), self.next_index)

    def other_task_with_the_same_aircraft_and_pilot(self, contestant, private=False):
        """
        A second task that uses this flight's aircraft and pilot at the same time: of the same contest, or (private) of a
        private contest the viewer may not open.
        """
        contest = self.contest
        if private:
            contest = Contest.objects.create(
                name="Secret contest",
                time_zone="Europe/Oslo",
                start_time=base.TASK_START,
                finish_time=base.TASK_FINISH,
                location="60.0,11.0",
                is_public=False,
            )
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Other", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        other = NavigationTask.create(
            name="Other Task",
            original_scorecard=self.scorecard,
            contest=contest,
            route=route,
            start_time=base.TASK_START,
            finish_time=base.TASK_FINISH,
        )
        Contestant.objects.create(
            navigation_task=other,
            team=contestant.team,
            contestant_number=1,
            takeoff_time=contestant.takeoff_time,
            tracker_start_time=contestant.tracker_start_time,
            finished_by_time=contestant.finished_by_time,
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        return other

    @staticmethod
    def shapes(queries):
        """The queries by shape (numbers blanked), for the message of a failure: which query grew."""
        counts = collections.Counter(re.sub(r"\d+", "N", q["sql"])[:160] for q in queries.captured_queries)
        return counts

    def assert_same_queries(self, few, many):
        grown = {shape: (few[shape], many[shape]) for shape in many if few[shape] != many[shape]}
        self.assertEqual({}, grown)

    def fetch(self):
        # The first read of a new flight stores its gate times (once); the second shows what every read costs
        self.client.get(self.detail_url)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.detail_url)
        self.assertEqual(200, response.status_code, response.content)
        return response.json(), self.shapes(queries), queries


class TestQueryCount(QueryBase):
    def test_the_number_of_queries_does_not_grow_with_the_flights(self, *_args):
        self.add_flights(3)
        _, few, _ = self.fetch()
        self.add_flights(27)
        data, many, queries = self.fetch()
        self.assertEqual(30, len(data["contestant_set"]))
        self.assert_same_queries(few, many)

    def test_the_number_of_queries_does_not_grow_when_flights_overlap_other_tasks(self, *_args):
        self.add_flights(3)
        flights = list(Contestant.objects.filter(navigation_task=self.navigation_task))
        other = self.other_task_with_the_same_aircraft_and_pilot(flights[0])
        _, few, _ = self.fetch()
        self.add_flights(12)
        for flight in Contestant.objects.filter(navigation_task=self.navigation_task).exclude(pk=flights[0].pk)[:10]:
            Contestant.objects.create(
                navigation_task=other,
                team=flight.team,
                contestant_number=flight.contestant_number + 100,
                takeoff_time=flight.takeoff_time,
                tracker_start_time=flight.tracker_start_time,
                finished_by_time=flight.finished_by_time,
                air_speed=70,
                minutes_to_starting_point=5,
                wind_speed=0,
                wind_direction=0,
            )
        data, many, queries = self.fetch()
        self.assertEqual(15, len(data["contestant_set"]))
        self.assert_same_queries(few, many)


class TestSameAnswer(QueryBase):
    def expected(self, flight, viewer):
        """What the flight gives for itself (the old, query-per-flight way) for [viewer], as the serializer shows it."""
        overlaps = flight.get_overlapping_tasks(viewer=viewer, restrict=True)
        tasks = [
            {
                "task_id": item["task"].pk if item["visible"] else None,
                "task_name": item["task"].name if item["visible"] else None,
                "contest_id": item["task"].contest.pk if item["visible"] else None,
                "reason": ", ".join(sorted(item["reasons"])),
                "visible": item["visible"],
            }
            for item in overlaps
        ]
        return tasks, flight.get_overlap_warnings(viewer=viewer, restrict=True)

    def check(self, private):
        self.add_flights(4)
        flights = list(Contestant.objects.filter(navigation_task=self.navigation_task).order_by("pk"))
        self.other_task_with_the_same_aircraft_and_pilot(flights[1], private=private)
        # Two flights of this task that share an aircraft at overlapping times
        shared = Aeroplane.objects.create(registration="LN-SHARED")
        Team.objects.filter(pk__in=[flights[2].team_id, flights[3].team_id]).update(aeroplane=shared)
        Contestant.objects.filter(pk=flights[3].pk).update(
            takeoff_time=flights[2].takeoff_time + minutes(10),
            tracker_start_time=flights[2].tracker_start_time + minutes(10),
            finished_by_time=flights[2].finished_by_time + minutes(10),
        )
        data, _, _ = self.fetch()
        by_pk = {item["id"]: item for item in data["contestant_set"]}
        self.assertTrue(any(item["overlap_warnings"] for item in by_pk.values()))
        seen = []
        for flight in Contestant.objects.filter(navigation_task=self.navigation_task):
            flight = Contestant.objects.select_related("team__crew__member1", "team__aeroplane").get(pk=flight.pk)
            tasks, warnings = self.expected(flight, self.user)
            seen.extend(tasks)

            def key(t):
                return (t["task_id"] is None, t["task_id"] or 0, t["reason"])

            self.assertEqual(sorted(tasks, key=key), sorted(by_pk[flight.pk]["overlapping_tasks"], key=key))
            self.assertEqual(warnings, by_pk[flight.pk]["overlap_warnings"])
        return seen, data

    def test_the_bulk_answer_equals_what_each_flight_works_out_for_itself(self, *_args):
        seen, _ = self.check(private=False)
        self.assertTrue(any(item["visible"] and item["task_name"] == "Other Task" for item in seen))

    def test_for_a_viewer_without_access_the_bulk_answer_hides_the_other_task_like_the_single_one(self, *_args):
        seen, data = self.check(private=True)
        hidden = [item for item in seen if not item["visible"]]
        self.assertTrue(hidden)
        for item in hidden:
            self.assertEqual((None, None, None), (item["task_id"], item["task_name"], item["contest_id"]))
        self.assertNotIn("Secret contest", str(data))
        self.assertNotIn("Other Task", str(data["contestant_set"]))


class TestContestTeamsInOneRequest(QueryBase):
    def contest_teams(self, nested=True):
        url = reverse("contestteams-list", kwargs={"contest_pk": self.contest.id})
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url, {"nested": "true"} if nested else {})
        self.assertEqual(200, response.status_code, response.content)
        return response.json(), len(queries)

    def test_the_teams_come_with_their_team_in_full_and_in_a_fixed_number_of_queries(self, *_args):
        data, few = self.contest_teams()
        for i in range(12):
            self.make_team(40 + i)
        data, many = self.contest_teams()
        self.assertEqual(15, len(data))
        self.assertEqual(few, many)
        first = data[0]
        self.assertEqual("Pilot1", first["team"]["crew"]["member1"]["first_name"])
        self.assertEqual("LN-S1", first["team"]["aeroplane"]["registration"])
        self.assertIn("is_user_pilot", first)

    def test_the_team_is_the_same_as_the_team_endpoint_gives(self, *_args):
        data, _ = self.contest_teams()
        team_id = data[0]["team"]["id"]
        self.assertEqual(self.client.get(reverse("teams-detail", kwargs={"pk": team_id})).json(), data[0]["team"])

    def test_without_the_parameter_the_list_is_what_it_was(self, *_args):
        data, _ = self.contest_teams(nested=False)
        self.assertIsInstance(data[0]["team"], int)


class TestTaskDetailNamesTheContest(QueryBase):
    def test_the_detail_names_the_contest_for_the_start_list(self, *_args):
        self.add_flights(1)
        data, _, _ = self.fetch()
        self.assertEqual("Safety Contest", data["contest_name"])
        self.assertTrue(data["user_has_change_permission"])
