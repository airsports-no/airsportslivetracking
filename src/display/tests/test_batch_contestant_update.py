"""
The batch update of a task's flights (wind and/or a shift of the times): the finish is worked out again, a flight that has
started is skipped by name, a refused change leaves everything as it was, and the old flight order of a changed flight is
removed, and the contest is locked before the flights are read. Fixed dates only (base.FIRST).
"""

from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from display.contestant_scheduling.schedule_contestants import _flight_minutes
from display.models import Contestant, EmailMapLink
from display.services import tracking_window
from display.tests import test_schedule_contestants_safety as base

FIRST = base.FIRST
minutes = base.minutes


class BatchBase(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.batch_url = reverse(
            "navigationtasks-batch-update-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        # Slow aircraft: the serialiser accepts a wind up to 40 kt, which then leaves no ground speed
        self.flights = [
            self.make_flight(ct, FIRST + minutes(60 * i), i + 1, air_speed=35) for i, ct in enumerate(self.teams)
        ]

    def batch(self, flights=None, **body):
        ids = [f.pk for f in (flights or self.flights)]
        return self.client.post(self.batch_url, {"contestant_ids": ids, **body}, format="json")


class TestRecalculation(BatchBase):
    def test_a_new_wind_gives_the_flight_the_finish_of_the_new_wind(self, *_args):
        response = self.batch(update_wind=True, wind_speed=20, wind_direction=90)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(3, response.data["updated"])
        self.assertEqual([], response.data["skipped"])
        for flight in self.flights:
            flight.refresh_from_db()
            duration = _flight_minutes(self.navigation_task, 35, 20, 90, 5, {})
            self.assertEqual(
                tracking_window.finished_by_time(flight.takeoff_time + minutes(duration)), flight.finished_by_time
            )
            self.assertEqual(20, flight.wind_speed)

    def test_a_shift_moves_all_three_times(self, *_args):
        before = [(f.tracker_start_time, f.takeoff_time, f.finished_by_time) for f in self.flights]
        response = self.batch(shift_times=True, time_shift_minutes=-10)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        for flight, old in zip(self.flights, before):
            flight.refresh_from_db()
            self.assertEqual(
                tuple(t - minutes(10) for t in old),
                (flight.tracker_start_time, flight.takeoff_time, flight.finished_by_time),
            )


class TestFlightsThatMayNotBeChanged(BatchBase):
    def test_a_started_flight_is_skipped_and_named_the_others_change(self, *_args):
        started = self.flights[1]
        track = started.contestanttrack
        track.calculator_started = True
        track.save()
        takeoff_before = started.takeoff_time

        response = self.batch(shift_times=True, time_shift_minutes=15)

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(2, response.data["updated"])
        self.assertEqual([started.pk], [item["id"] for item in response.data["skipped"]])
        self.assertIn("Pilot2", response.data["skipped"][0]["label"])
        self.assertIn("started", response.data["skipped"][0]["reason"])
        started.refresh_from_db()
        self.assertEqual(takeoff_before, started.takeoff_time)

    def test_a_flight_with_a_running_calculator_is_skipped(self, *_args):
        with patch("display.viewsets.is_calculator_running", side_effect=lambda pk: pk == self.flights[0].pk):
            response = self.batch(shift_times=True, time_shift_minutes=15)
        self.assertEqual(2, response.data["updated"])
        self.assertIn("running", response.data["skipped"][0]["reason"])


class TestRefusals(BatchBase):
    def test_a_wind_that_leaves_no_ground_speed_changes_nothing_and_says_why(self, *_args):
        def state():
            return list(Contestant.objects.order_by("pk").values_list("pk", "wind_speed", "finished_by_time"))

        before = state()
        response = self.batch(update_wind=True, wind_speed=40, wind_direction=0)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("ground speed", response.data["detail"])
        self.assertIn("#1", response.data["detail"])
        self.assertEqual(before, state())

    def test_a_rule_of_the_flight_refusing_the_change_is_a_400_and_rolls_back_the_earlier_flights(self, *_args):
        # The last flight has a finish at its own take-off: a shift of the finish alone cannot break it, so make the
        # take-off after the finish by moving only the finish back, which Contestant.clean refuses once shifted.
        last = self.flights[2]
        Contestant.objects.filter(pk=last.pk).update(finished_by_time=last.takeoff_time - minutes(1))
        before = list(Contestant.objects.order_by("pk").values_list("pk", "takeoff_time"))
        response = self.batch(shift_times=True, time_shift_minutes=30)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("#3", response.data["detail"])
        self.assertEqual(before, list(Contestant.objects.order_by("pk").values_list("pk", "takeoff_time")))

    def test_input_that_does_nothing_or_is_incomplete_is_a_readable_400(self, *_args):
        for body in ({}, {"update_wind": True}, {"shift_times": True}):
            response = self.batch(**body)
            self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, (body, response.content))
            self.assertTrue(response.json()["non_field_errors"][0])

    def test_a_flight_of_another_task_is_refused(self, *_args):
        response = self.client.post(
            self.batch_url,
            {"contestant_ids": [self.flights[0].pk, 99999999], "shift_times": True, "time_shift_minutes": 5},
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)


class TestFlightOrderAndLock(BatchBase):
    def test_a_shift_removes_the_old_flight_order_of_each_changed_flight_once(self, *_args):
        for flight in self.flights:
            EmailMapLink.objects.create(contestant=flight, orders=b"x")
        response = self.batch(shift_times=True, time_shift_minutes=20)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(0, EmailMapLink.objects.count())

    def test_a_refused_batch_keeps_every_flight_order(self, *_args):
        for flight in self.flights:
            EmailMapLink.objects.create(contestant=flight, orders=b"x")
        response = self.batch(
            update_wind=True, wind_speed=40, wind_direction=0, shift_times=True, time_shift_minutes=20
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(3, EmailMapLink.objects.count())

    def test_the_contest_is_locked_before_the_flights_are_read(self, *_args):
        with CaptureQueriesContext(connection) as queries:
            response = self.batch(shift_times=True, time_shift_minutes=5)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        sql = [q["sql"] for q in queries.captured_queries]
        lock = next(
            i for i, text in enumerate(sql) if "FOR UPDATE" in text and "display_contest`" in text.replace('"', "`")
        )
        first_read = next(
            i
            for i, text in enumerate(sql)
            if "display_contestant" in text.replace('"', "`").replace("`", "")
            and text.startswith("SELECT")
            and i > 0
            and "FOR UPDATE" not in text
        )
        self.assertLess(lock, first_read)
