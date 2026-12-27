"""
Faults found making the tutorial "Changing many contestants at once":

- "Clear contestants" deleted flown flights with their tracks and scores. It now deletes only the flights the batch update
  may change, keeps the others and names them with the reason; deleting flown flights too is a separate, explicit choice.
- Saving a flight in the contestant form did not work out the finish again after an airspeed change (the batch update does
  on a wind change), and lost the seconds of the times.

Fixed dates only (base.FIRST).
"""

import datetime
from unittest.mock import patch

from django.urls import reverse
from rest_framework import status

from display.contestant_scheduling.schedule_contestants import _flight_minutes
from display.models import Contestant, ContestantReceivedPosition, ScoreLogEntry, TaskSummary, TeamTestScore
from display.services import tracking_window
from display.tests import test_schedule_contestants_safety as base

FIRST = base.FIRST
minutes = base.minutes


class Base(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.flights = [self.make_flight(ct, FIRST + minutes(60 * i), i + 1) for i, ct in enumerate(self.teams)]

    def fly(self, flight, points=50):
        """The flight has flown and is scored: a started calculator, a score log entry, and the team's result."""
        track = flight.contestanttrack
        track.calculator_started = True
        track.calculator_finished = True
        track.score = points
        track.save()
        ScoreLogEntry.objects.create(contestant=flight, time=flight.takeoff_time, points=points, message="gate")
        TeamTestScore.objects.create(team=flight.team, task_test=self.navigation_task.tasktest, points=points)


class TestClearContestants(Base):
    def setUp(self):
        super().setUp()
        self.clear_url = reverse(
            "navigationtasks-remove-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )

    def test_flown_flights_are_kept_and_named_the_others_removed(self):
        flown = self.flights[1]
        self.fly(flown, points=50)
        task = self.navigation_task.tasktest.task
        self.assertEqual(50, TaskSummary.objects.get(task=task, team=flown.team).points)

        response = self.client.post(self.clear_url, {}, format="json")

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(2, response.data["deleted"])
        self.assertEqual([flown.pk], [item["id"] for item in response.data["kept"]])
        self.assertIn("Pilot2", response.data["kept"][0]["label"])
        self.assertIn("started", response.data["kept"][0]["reason"])
        self.assertEqual([flown.pk], list(self.navigation_task.contestant_set.values_list("pk", flat=True)))
        # The kept flight's track, score log and the results of its team are untouched
        self.assertTrue(ScoreLogEntry.objects.filter(contestant=flown).exists())
        self.assertEqual(50, TeamTestScore.objects.get(team=flown.team, task_test=self.navigation_task.tasktest).points)
        self.assertEqual(50, TaskSummary.objects.get(task=task, team=flown.team).points)

    def test_a_flight_with_received_positions_or_a_busy_calculator_is_kept(self):
        ContestantReceivedPosition.objects.create(
            contestant=self.flights[0], time=FIRST, latitude=60, longitude=11, altitude=0, speed=0, course=0
        )
        with patch("display.viewsets.is_dispatch_pending", side_effect=lambda pk: pk == self.flights[2].pk):
            response = self.client.post(self.clear_url, {}, format="json")
        self.assertEqual(1, response.data["deleted"])
        reasons = {item["id"]: item["reason"] for item in response.data["kept"]}
        self.assertEqual({self.flights[0].pk, self.flights[2].pk}, set(reasons))
        self.assertIn("track", reasons[self.flights[0].pk])
        self.assertIn("about to start", reasons[self.flights[2].pk])

    def test_removing_an_unflown_flight_keeps_the_score_of_the_same_teams_flown_flight(self):
        # A team can fly a task twice: its score is the flown flight's, and must not go with the unflown one
        flown = self.flights[0]
        self.fly(flown, points=40)
        again = self.make_flight(self.teams[0], FIRST + minutes(300), 9)
        task = self.navigation_task.tasktest.task

        response = self.client.post(self.clear_url, {}, format="json")

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertFalse(Contestant.objects.filter(pk=again.pk).exists())
        self.assertEqual(40, TeamTestScore.objects.get(team=flown.team, task_test=self.navigation_task.tasktest).points)
        self.assertEqual(40, TaskSummary.objects.get(task=task, team=flown.team).points)

    def test_a_reset_unflown_second_flight_does_not_leave_its_score_as_the_teams_result(self):
        # The team's second flight was reset (a restart writes its empty score into the team's shared result row): when
        # it is removed the row is rebuilt from the flown flight that stays
        flown = self.flights[0]
        self.fly(flown, points=40)
        again = self.make_flight(self.teams[0], FIRST + minutes(300), 9)
        again.contestanttrack.reset()
        task_test = self.navigation_task.tasktest
        self.assertEqual(0, TeamTestScore.objects.get(team=flown.team, task_test=task_test).points)

        response = self.client.post(self.clear_url, {}, format="json")

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertFalse(Contestant.objects.filter(pk=again.pk).exists())
        self.assertEqual(40, TeamTestScore.objects.get(team=flown.team, task_test=task_test).points)
        self.assertEqual(40, TaskSummary.objects.get(task=task_test.task, team=flown.team).points)

    def test_include_flown_deletes_every_flight_and_its_results(self):
        flown = self.flights[1]
        self.fly(flown)
        task = self.navigation_task.tasktest.task

        response = self.client.post(self.clear_url, {"include_flown": True}, format="json")

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(3, response.data["deleted"])
        self.assertEqual([], response.data["kept"])
        self.assertEqual(0, self.navigation_task.contestant_set.count())
        self.assertFalse(ScoreLogEntry.objects.filter(contestant_id=flown.pk).exists())
        self.assertFalse(
            TeamTestScore.objects.filter(team=flown.team, task_test=self.navigation_task.tasktest).exists()
        )
        self.assertFalse(TaskSummary.objects.filter(task=task, team=flown.team, points__gt=0).exists())


class TestContestantEdit(Base):
    def edit_url(self, flight):
        return reverse(
            "contestants-detail",
            kwargs={"contest_pk": self.contest.id, "navigationtask_pk": self.navigation_task.id, "pk": flight.pk},
        )

    def form_payload(self, flight, **changes):
        """What the contestant form sends: every field, the times as they were unless changed."""
        data = {
            "contestant_number": flight.contestant_number,
            "team": flight.team_id,
            "tracking_service": flight.tracking_service,
            "tracking_device": flight.tracking_device,
            "tracker_device_id": flight.tracker_device_id,
            "takeoff_time": flight.takeoff_time.isoformat(),
            "adaptive_start": flight.adaptive_start,
            "tracker_start_time": flight.tracker_start_time.isoformat(),
            "finished_by_time": flight.finished_by_time.isoformat(),
            "minutes_to_starting_point": flight.minutes_to_starting_point,
            "air_speed": flight.air_speed,
            "wind_direction": flight.wind_direction,
            "wind_speed": flight.wind_speed,
        }
        data.update(changes)
        return data

    def expected_finish(self, flight, air_speed, wind_speed, wind_direction):
        duration = _flight_minutes(
            self.navigation_task, air_speed, wind_speed, wind_direction, flight.minutes_to_starting_point, {}
        )
        return tracking_window.finished_by_time(flight.takeoff_time + minutes(duration))

    def test_a_new_airspeed_gives_the_finish_the_batch_update_would_give(self):
        flight = self.flights[0]
        response = self.client.put(self.edit_url(flight), self.form_payload(flight, air_speed=95), format="json")
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(95, flight.air_speed)
        self.assertEqual(self.expected_finish(flight, 95, 0, 0), flight.finished_by_time)

    def test_the_finish_is_the_same_as_the_batch_update_gives_for_the_same_wind(self):
        edited, batched = self.flights[0], self.flights[1]
        response = self.client.put(
            self.edit_url(edited), self.form_payload(edited, wind_speed=12, wind_direction=250), format="json"
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        batch_url = reverse(
            "navigationtasks-batch-update-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        response = self.client.post(
            batch_url,
            {"contestant_ids": [batched.pk], "update_wind": True, "wind_speed": 12, "wind_direction": 250},
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        edited.refresh_from_db()
        batched.refresh_from_db()
        self.assertEqual(edited.finished_by_time - edited.takeoff_time, batched.finished_by_time - batched.takeoff_time)
        self.assertEqual(self.expected_finish(edited, 70, 12, 250), edited.finished_by_time)

    def test_a_flown_flight_keeps_its_finish(self):
        flight = self.flights[0]
        # Before the calculator started: Contestant.clean refuses timing changes after
        ContestantReceivedPosition.objects.create(
            contestant=flight, time=FIRST, latitude=60, longitude=11, altitude=0, speed=0, course=0
        )
        finish_before = flight.finished_by_time
        response = self.client.put(self.edit_url(flight), self.form_payload(flight, air_speed=95), format="json")
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(95, flight.air_speed)
        self.assertEqual(finish_before, flight.finished_by_time)

    def test_a_finish_changed_by_hand_is_kept(self):
        flight = self.flights[0]
        by_hand = flight.finished_by_time + minutes(30)
        response = self.client.put(
            self.edit_url(flight),
            self.form_payload(flight, air_speed=95, finished_by_time=by_hand.isoformat()),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(by_hand, flight.finished_by_time)

    def test_a_finish_typed_with_a_moved_takeoff_is_kept(self):
        flight = self.flights[0]
        takeoff = flight.takeoff_time + minutes(20)
        by_hand = takeoff + minutes(75)
        response = self.client.put(
            self.edit_url(flight),
            self.form_payload(
                flight, air_speed=95, takeoff_time=takeoff.isoformat(), finished_by_time=by_hand.isoformat()
            ),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(by_hand, flight.finished_by_time)

    def test_the_finish_the_form_derives_from_a_moved_takeoff_is_recalculated(self):
        # The form sets the finish to two hours after a moved take-off by itself: that is not a finish typed by hand
        flight = self.flights[0]
        takeoff = flight.takeoff_time + minutes(20)
        response = self.client.put(
            self.edit_url(flight),
            self.form_payload(
                flight,
                air_speed=95,
                takeoff_time=takeoff.isoformat(),
                finished_by_time=(takeoff + minutes(120)).isoformat(),
            ),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(takeoff, flight.takeoff_time)
        self.assertEqual(self.expected_finish(flight, 95, 0, 0), flight.finished_by_time)

    def test_the_finish_follows_a_takeoff_moved_by_a_scheduling_run_meanwhile(self):
        # The recalculation reads the flight under the contest's lock: a run that moved the take-off after the request
        # loaded the flight is the take-off the finish follows
        flight = self.flights[0]
        payload = self.form_payload(flight, air_speed=95)
        # A partial save that does not send the times (the partial serialiser takes the team as a nested object)
        del payload["takeoff_time"], payload["tracker_start_time"], payload["team"]
        moved = flight.takeoff_time + minutes(45)
        original_refresh = Contestant.refresh_from_db

        def run_commits_meanwhile(instance, *args, **kwargs):
            if instance.pk == flight.pk and not getattr(run_commits_meanwhile, "done", False):
                run_commits_meanwhile.done = True
                Contestant.objects.filter(pk=flight.pk).update(
                    takeoff_time=moved, tracker_start_time=moved - minutes(15)
                )
            return original_refresh(instance, *args, **kwargs)

        with patch.object(Contestant, "refresh_from_db", run_commits_meanwhile):
            response = self.client.patch(self.edit_url(flight), payload, format="json")
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(moved, flight.takeoff_time)
        self.assertEqual(self.expected_finish(flight, 95, 0, 0), flight.finished_by_time)

    def test_a_wind_that_leaves_no_ground_speed_is_refused(self):
        flight = self.flights[0]
        response = self.client.put(
            self.edit_url(flight), self.form_payload(flight, air_speed=30, wind_speed=35), format="json"
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code, response.content)
        self.assertIn("ground speed", response.data["wind_speed"][0])

    def test_seconds_survive_a_save(self):
        flight = self.flights[0]
        with_seconds = flight.finished_by_time + datetime.timedelta(seconds=19)
        takeoff = flight.takeoff_time + datetime.timedelta(seconds=7)
        Contestant.objects.filter(pk=flight.pk).update(finished_by_time=with_seconds, takeoff_time=takeoff)
        flight.refresh_from_db()

        # A form that sends the times back with their seconds
        response = self.client.put(
            self.edit_url(flight), self.form_payload(flight, tracker_device_id="x1"), format="json"
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual((takeoff, with_seconds), (flight.takeoff_time, flight.finished_by_time))

        # An older form without seconds in its fields: an unchanged time keeps its seconds
        response = self.client.put(
            self.edit_url(flight),
            self.form_payload(
                flight,
                takeoff_time=takeoff.replace(second=0).isoformat(),
                finished_by_time=with_seconds.replace(second=0).isoformat(),
                tracker_start_time=flight.tracker_start_time.replace(second=0).isoformat(),
            ),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual((takeoff, with_seconds), (flight.takeoff_time, flight.finished_by_time))

    def test_a_time_changed_to_other_seconds_is_kept_as_typed(self):
        flight = self.flights[0]
        stored = flight.finished_by_time.replace(second=19)
        Contestant.objects.filter(pk=flight.pk).update(finished_by_time=stored)
        flight.refresh_from_db()
        typed = stored.replace(second=30)
        typed_takeoff = flight.takeoff_time.replace(second=45)
        response = self.client.put(
            self.edit_url(flight),
            self.form_payload(flight, finished_by_time=typed.isoformat(), takeoff_time=typed_takeoff.isoformat()),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual((typed_takeoff, typed), (flight.takeoff_time, flight.finished_by_time))

    # A finish the batch update stored with fractional seconds (06:45:19.884227) came back from the form as whole seconds,
    # was taken for a finish typed by hand and kept: an airspeed change after a wind change did not move the finish.

    def batch_wind(self, flights, wind_speed=12, wind_direction=250, **extra):
        batch_url = reverse(
            "navigationtasks-batch-update-contestants",
            kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id},
        )
        response = self.client.post(
            batch_url,
            {
                "contestant_ids": [flight.pk for flight in flights],
                "update_wind": True,
                "wind_speed": wind_speed,
                "wind_direction": wind_direction,
                **extra,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)

    def whole_second_form_payload(self, flight, **changes):
        """What the contestant form sends: its time fields hold whole seconds."""
        data = self.form_payload(flight, **changes)
        for name in ("takeoff_time", "tracker_start_time", "finished_by_time"):
            if name not in changes:
                data[name] = getattr(flight, name).replace(microsecond=0).isoformat()
        return data

    def test_the_batch_update_stores_whole_seconds(self):
        flight = self.flights[0]
        # A shift in fractional minutes too
        self.batch_wind([flight], shift_times=True, time_shift_minutes=0.123)
        flight.refresh_from_db()
        for moment in (flight.takeoff_time, flight.tracker_start_time, flight.finished_by_time):
            self.assertEqual(0, moment.microsecond, moment)

    def test_a_new_airspeed_after_a_batch_wind_change_recalculates_the_finish(self):
        flight = self.flights[0]
        self.batch_wind([flight])
        flight.refresh_from_db()
        finish_after_batch = flight.finished_by_time

        response = self.client.put(
            self.edit_url(flight), self.whole_second_form_payload(flight, air_speed=95), format="json"
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(95, flight.air_speed)
        self.assertEqual(self.expected_finish(flight, 95, 12, 250), flight.finished_by_time)
        self.assertLess(flight.finished_by_time, finish_after_batch)

    def test_a_stored_finish_with_fractional_seconds_is_recognised(self):
        # A finish an older batch update stored with fractional seconds
        flight = self.flights[0]
        fractional = flight.finished_by_time + datetime.timedelta(seconds=19, microseconds=884227)
        Contestant.objects.filter(pk=flight.pk).update(finished_by_time=fractional)
        flight.refresh_from_db()

        response = self.client.put(
            self.edit_url(flight), self.whole_second_form_payload(flight, air_speed=95), format="json"
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(self.expected_finish(flight, 95, 0, 0), flight.finished_by_time)

    def test_a_finish_typed_after_a_batch_wind_change_is_kept(self):
        flight = self.flights[0]
        self.batch_wind([flight])
        flight.refresh_from_db()
        by_hand = flight.finished_by_time.replace(microsecond=0) + datetime.timedelta(minutes=30, seconds=1)

        response = self.client.put(
            self.edit_url(flight),
            self.whole_second_form_payload(flight, air_speed=95, finished_by_time=by_hand.isoformat()),
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(95, flight.air_speed)
        self.assertEqual(by_hand, flight.finished_by_time)

    def test_the_finish_the_form_derives_from_a_takeoff_stored_with_fractional_seconds_is_recalculated(self):
        # The form shows the take-off in whole seconds and derives its finish from that: not a finish typed by hand
        flight = self.flights[0]
        fractional = flight.takeoff_time + datetime.timedelta(seconds=19, microseconds=371000)
        Contestant.objects.filter(pk=flight.pk).update(takeoff_time=fractional)
        flight.refresh_from_db()
        shown = fractional.replace(microsecond=0)

        response = self.client.put(
            self.edit_url(flight),
            self.whole_second_form_payload(
                flight,
                air_speed=95,
                takeoff_time=shown.isoformat(),
                finished_by_time=(shown + minutes(120)).isoformat(),
            ),
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(shown, flight.takeoff_time)
        self.assertEqual(self.expected_finish(flight, 95, 0, 0), flight.finished_by_time)

    def test_a_finish_is_stored_rounded_up_to_the_second(self):
        planned_landing = FIRST + datetime.timedelta(seconds=10, microseconds=1)
        self.assertEqual(
            FIRST + minutes(tracking_window.FINISH_MARGIN_MINUTES) + datetime.timedelta(seconds=11),
            tracking_window.finished_by_time(planned_landing),
        )
        self.assertEqual(
            FIRST - minutes(15) + datetime.timedelta(seconds=10), tracking_window.tracker_start_time(planned_landing)
        )
