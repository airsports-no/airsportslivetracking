"""
Review follow-up of the scheduling data-safety work: a confirmation is bound to the times that were shown, a flight that starts
during a run is left alone, only an unusable value of a flight is replaced, the preview sees a shared tracker, gate times that
a caller submits survive the change of a flight, and the self-booked tracking window on a route without timed gates.
"""

import datetime
from unittest.mock import PropertyMock, patch

from django.urls import reverse
from rest_framework import status

from display.contestant_scheduling import schedule_contestants as sc
from display.models import (
    Contestant,
    ContestantUploadedTrack,
    ContestTeam,
    EditableRoute,
    NavigationTask,
)
from display.services import tracking_window
from display.services.self_registration import create_self_managed_contestant
from display.tests import test_schedule_contestants_safety as base

FIRST = base.FIRST
minutes = base.minutes


class FollowupBase(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))


class TestAConfirmationIsBoundToTheTimesShown(FollowupBase):
    def test_a_run_whose_times_differ_from_the_check_is_refused_and_shows_what_it_would_do(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        checked = self.preview(next_takeoff_time=(FIRST + minutes(30)).isoformat())

        # The same selection and the same fingerprint, but another start of the schedule: another plan
        response = self.post(next_takeoff_time=(FIRST + minutes(90)).isoformat(), fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual("plan_changed", response.data["code"])
        self.assertNotEqual(checked["fingerprint"], response.data["plan"]["fingerprint"])

    def test_nothing_is_written_when_it_is_refused(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        before = self.snapshot()
        checked = self.preview(next_takeoff_time=(FIRST + minutes(30)).isoformat())

        self.post(next_takeoff_time=(FIRST + minutes(90)).isoformat(), fingerprint=checked["fingerprint"])

        self.assertEqual(before, self.snapshot())

    def test_the_fingerprint_changes_with_a_time_even_when_the_same_flights_are_involved(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        one = self.preview(next_takeoff_time=(FIRST + minutes(30)).isoformat())
        other = self.preview(next_takeoff_time=(FIRST + minutes(90)).isoformat())
        self.assertNotEqual(one["fingerprint"], other["fingerprint"])
        again = self.preview(next_takeoff_time=(FIRST + minutes(30)).isoformat())
        self.assertEqual(one["fingerprint"], again["fingerprint"])

    def test_a_repeated_check_of_the_same_problem_does_not_search_again(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        times = {"next_takeoff_time": (FIRST + minutes(30)).isoformat()}
        one = self.preview(**times)
        with patch.object(sc, "Solver", side_effect=AssertionError("searched again")):
            again = self.preview(**times)
        self.assertEqual(one["fingerprint"], again["fingerprint"])
        self.assertEqual(one["retimed"], again["retimed"])


class _ChangeBeforeTheLock:
    """
    Something that happens after the check of the confirmation and before the run takes the contest's lock (another organiser, a
    calculator): committed, as it would be, before the run's transaction begins.
    """

    def __init__(self, change):
        self.change = change
        self.original = sc._check_confirmation

    def __call__(self, *args, **kwargs):
        self.original(*args, **kwargs)
        self.change()

    def patch(self):
        return patch.object(sc, "_check_confirmation", self)


class TestARunWritesOnlyWhatWasPlanned(FollowupBase):
    """The run reads what it plans from again under the contest's lock; if that changed nothing is written (409, new plan)."""

    def start(self, flight):
        track = flight.contestanttrack
        track.calculator_started = True
        track.save()

    def test_a_flight_that_starts_before_the_write_gives_a_new_plan_and_nothing_is_deleted(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        doomed = self.navigation_task.contestant_set.get(team=self.teams[2].team)
        other = self.navigation_task.contestant_set.get(team=self.teams[1].team)
        checked = self.preview(contest_teams=[self.teams[0].pk])
        self.assertEqual({doomed.pk, other.pk}, {item["contestant"] for item in checked["deletions"]})
        before = self.snapshot()

        with _ChangeBeforeTheLock(lambda: self.start(doomed)).patch():
            response = self.post(contest_teams=[self.teams[0].pk], fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual("plan_changed", response.data["code"])
        self.assertEqual(before, self.snapshot())
        # What it would do now: the started flight is kept, and only the other one is deleted
        self.assertEqual([other.pk], [item["contestant"] for item in response.data["plan"]["deletions"]])
        self.assertIn(doomed.pk, [item["contestant"] for item in response.data["plan"]["kept_flown"]])

    def test_a_flight_another_organiser_moved_meanwhile_is_not_saved_over(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        flight = self.navigation_task.contestant_set.get(team=self.teams[0].team)
        old = flight.takeoff_time
        checked = self.preview(next_takeoff_time=(FIRST + minutes(90)).isoformat())
        moved = old + minutes(30)

        with _ChangeBeforeTheLock(lambda: Contestant.objects.filter(pk=flight.pk).update(takeoff_time=moved)).patch():
            response = self.post(next_takeoff_time=(FIRST + minutes(90)).isoformat(), fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(moved, flight.takeoff_time)
        shown = {item["contestant"]: item["old_takeoff_time"] for item in response.data["plan"]["retimed"]}
        self.assertEqual(moved.isoformat(), shown[flight.pk])

    def other_task(self):
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Other", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        return NavigationTask.create(
            name="Other Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=base.TASK_START.isoformat(),
            finish_time=base.TASK_FINISH.isoformat(),
        )

    def test_the_warning_is_absent_from_the_preview_and_present_in_the_409_of_the_run_under_the_lock(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        other_task = self.other_task()
        flight = self.navigation_task.contestant_set.get(team=self.teams[0].team)
        # The flight that is re-timed itself uses the physical tracker (a flight keeps its own tracker in a run)
        Contestant.objects.filter(pk=flight.pk).update(tracking_device="device", tracker_device_id="SHARED-1")
        flight.refresh_from_db()
        later = (FIRST + minutes(30)).isoformat()
        dry = self.post(dry_run=True, next_takeoff_time=later)
        checked = dry.data["plan"]
        self.assertTrue(checked["retimed"])
        self.assertFalse(any("Other Task" in warning for warning in dry.data["warnings"]), dry.data["warnings"])

        def changed_after_the_check():
            # What was checked is no longer true (a flight moved) and the new plan clashes with another task's tracker
            Contestant.objects.filter(pk=flight.pk).update(takeoff_time=flight.takeoff_time + minutes(7))
            self.make_flight(
                self.teams[1],
                FIRST + minutes(35),
                1,
                navigation_task=other_task,
                tracking_device="device",
                tracker_device_id="SHARED-1",
            )

        with _ChangeBeforeTheLock(changed_after_the_check).patch():
            response = self.post(next_takeoff_time=later, fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual([sc.CHANGED_MEANWHILE], response.data["messages"])
        self.assertTrue(any("Other Task" in warning for warning in response.data["warnings"]), response.data["warnings"])

    def test_a_plan_that_changed_before_the_confirmation_is_refused_with_the_warnings_of_the_new_plan(self, *_args):
        # The check of the confirmation itself (before the lock): the fingerprint no longer fits the plan now
        ContestTeam.objects.filter(pk=self.teams[0].pk).update(tracking_device="device", tracker_device_id="SHARED-1")
        other_task = self.other_task()
        dry = self.post(dry_run=True, contest_teams=[self.teams[0].pk])
        self.assertFalse(any("Other Task" in warning for warning in dry.data["warnings"]), dry.data["warnings"])
        self.make_flight(
            self.teams[1],
            FIRST + minutes(5),
            1,
            navigation_task=other_task,
            tracking_device="device",
            tracker_device_id="SHARED-1",
        )

        response = self.post(contest_teams=[self.teams[0].pk], fingerprint="not-what-was-checked")

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertTrue(any("Other Task" in warning for warning in response.data["warnings"]), response.data["warnings"])

    def test_a_task_change_between_building_the_flights_and_the_hash_is_caught_under_the_lock(self, *_args):
        original = sc._inputs_hash
        calls = []

        def changed_after_the_build(navigation_task, *args, **kwargs):
            if not calls:
                NavigationTask.objects.filter(pk=navigation_task.pk).update(wind_speed=navigation_task.wind_speed + 7)
            calls.append(1)
            return original(navigation_task, *args, **kwargs)

        with patch.object(sc, "_inputs_hash", changed_after_the_build):
            response = self.post()

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertFalse(self.navigation_task.contestant_set.exists())

    def test_a_gate_time_edit_made_before_the_lock_is_not_saved_over_by_the_re_time(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        flight = self.navigation_task.contestant_set.get(team=self.teams[0].team)
        flight.gate_times = {}
        flight.save()
        flight = Contestant.objects.get(pk=flight.pk)
        old_takeoff = flight.takeoff_time
        last = self.navigation_task.route.waypoints[-1].name
        edited = dict(flight.predefined_gate_times)
        edited[last] = FIRST + minutes(500)
        later = (FIRST + minutes(90)).isoformat()
        checked = self.preview(next_takeoff_time=later)

        # A gate-time-only edit, which the plan does not hash, commits after the plan was made
        with _ChangeBeforeTheLock(lambda: Contestant.objects.filter(pk=flight.pk).update(predefined_gate_times=edited)).patch():
            response = self.post(next_takeoff_time=later, fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        after = Contestant.objects.get(pk=flight.pk)
        shift = after.takeoff_time - old_takeoff
        self.assertNotEqual(shift, minutes(0))
        self.assertEqual(edited[last] + shift, after.predefined_gate_times[last])

    def test_a_run_that_deletes_everything_is_also_checked_under_the_lock(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        flight = self.navigation_task.contestant_set.get(team=self.teams[0].team)
        checked = self.preview(contest_teams=[])
        before = self.snapshot()

        with _ChangeBeforeTheLock(lambda: self.start(flight)).patch():
            response = self.post(contest_teams=[], fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual(before, self.snapshot())

    def test_a_track_uploaded_meanwhile_makes_the_flight_a_flown_one_and_is_not_deleted_with_it(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        doomed = self.navigation_task.contestant_set.get(team=self.teams[2].team)
        checked = self.preview(contest_teams=[self.teams[0].pk])
        self.assertIn(doomed.pk, {item["contestant"] for item in checked["deletions"]})

        with _ChangeBeforeTheLock(lambda: ContestantUploadedTrack.objects.create(contestant=doomed, track=[])).patch():
            response = self.post(contest_teams=[self.teams[0].pk], fingerprint=checked["fingerprint"])

        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertTrue(Contestant.objects.filter(pk=doomed.pk).exists())
        self.assertTrue(ContestantUploadedTrack.objects.filter(contestant=doomed).exists())
        self.assertIn(doomed.pk, [item["contestant"] for item in response.data["plan"]["kept_flown"]])

    def test_nothing_changing_meanwhile_applies_the_checked_result(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        checked = self.preview(next_takeoff_time=(FIRST + minutes(90)).isoformat())
        with _ChangeBeforeTheLock(lambda: None).patch():
            response = self.post(next_takeoff_time=(FIRST + minutes(90)).isoformat(), fingerprint=checked["fingerprint"])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        times = {item["contestant"]: item["new_takeoff_time"] for item in checked["retimed"]}
        for pk, takeoff in times.items():
            self.assertEqual(takeoff, Contestant.objects.get(pk=pk).takeoff_time.isoformat())


class TestThePreviewAndTheRunAgree(FollowupBase):
    """The check shows the final take-off times (whole minutes), and the run rebuilds its plan from them: no 409 for an unchanged input."""

    def test_a_flight_at_a_time_with_seconds_is_shown_as_re_timed_to_the_whole_minute_in_check_and_run(self, *_args):
        locked = self.make_flight(self.teams[2], FIRST + datetime.timedelta(seconds=50), 7, schedule_locked=True)
        off_the_minute = FIRST + minutes(5) + datetime.timedelta(seconds=50)
        flight = self.make_flight(self.teams[0], off_the_minute, 1)

        plan = self.preview(contest_teams=[self.teams[0].pk])
        self.assertEqual([(FIRST + minutes(6)).isoformat()], [item["new_takeoff_time"] for item in plan["retimed"]])
        response = self.post(contest_teams=[self.teams[0].pk], fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        locked.refresh_from_db()
        self.assertEqual(FIRST + minutes(6), flight.takeoff_time)
        self.assertEqual(FIRST + datetime.timedelta(seconds=50), locked.takeoff_time, "a locked flight keeps its seconds")

    def test_a_flight_moved_after_a_locked_one_at_a_second_offset_lands_on_the_next_whole_minute_in_check_and_run(self, *_args):
        self.make_flight(self.teams[2], FIRST + datetime.timedelta(seconds=50), 7, schedule_locked=True)
        flight = self.make_flight(self.teams[0], FIRST + minutes(5), 1)  # 4m10s after the locked one: too early

        plan = self.preview(contest_teams=[self.teams[0].pk])
        self.assertEqual([(FIRST + minutes(6)).isoformat()], [item["new_takeoff_time"] for item in plan["retimed"]])
        response = self.post(contest_teams=[self.teams[0].pk], fingerprint=plan["fingerprint"])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual(FIRST + minutes(6), flight.takeoff_time)


class TestARetimeNeedsAConfirmation(FollowupBase):
    def test_the_api_refuses_to_re_time_an_existing_flight_without_the_fingerprint_of_a_check(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        before = self.snapshot()
        response = self.post(next_takeoff_time=(FIRST + minutes(90)).isoformat())
        self.assertEqual(status.HTTP_409_CONFLICT, response.status_code, response.content)
        self.assertEqual("plan_changed", response.data["code"])
        self.assertEqual(before, self.snapshot())

    def test_a_run_that_only_creates_flights_needs_none(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)


class TestARetimeThatOnlyRemovesFractionalSecondsIsListed(FollowupBase):
    def test_a_flight_at_a_fraction_of_a_second_is_listed_as_re_timed(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        flight = self.navigation_task.contestant_set.get(team=self.teams[0].team)
        Contestant.objects.filter(pk=flight.pk).update(takeoff_time=flight.takeoff_time + datetime.timedelta(milliseconds=500))
        plan = self.preview()
        self.assertIn(flight.pk, [item["contestant"] for item in plan["retimed"]])
        self.assertTrue(plan["needs_confirmation"])
        # Without the fingerprint the API refuses; a flight already on the whole second needs nothing
        self.assertEqual(status.HTTP_409_CONFLICT, self.post().status_code)

    def test_a_flight_already_where_it_would_be_is_not_listed(self, *_args):
        self.assertEqual(status.HTTP_200_OK, self.post().status_code)
        self.assertEqual([], self.preview()["retimed"])


class TestOnlyTheUnusableValueIsReplaced(FollowupBase):
    def test_a_bad_minutes_to_the_starting_point_does_not_reset_speed_and_wind(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(200), 1, air_speed=60, wind_speed=8, wind_direction=90)
        Contestant.objects.filter(pk=flight.pk).update(minutes_to_starting_point=-3)

        response = self.confirmed_run(contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flight.refresh_from_db()
        self.assertEqual((60, 8, 90), (flight.air_speed, flight.wind_speed, flight.wind_direction))
        self.assertEqual(self.navigation_task.minutes_to_starting_point, flight.minutes_to_starting_point)

    def test_a_bad_speed_takes_the_teams_speed_and_keeps_a_wind_that_works_at_it(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(200), 1, wind_speed=8, wind_direction=90)
        Contestant.objects.filter(pk=flight.pk).update(air_speed=0)

        self.assertEqual(status.HTTP_200_OK, self.confirmed_run(contest_teams=[self.teams[0].pk]).status_code)

        flight.refresh_from_db()
        self.assertEqual((70, 8, 90), (flight.air_speed, flight.wind_speed, flight.wind_direction))


class TestThePreviewSeesASharedTracker(FollowupBase):
    def test_the_same_tracker_in_another_task_is_warned_about_although_crew_and_aircraft_differ(self, *_args):
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Other", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        other_task = NavigationTask.create(
            name="Other Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=base.TASK_START.isoformat(),
            finish_time=base.TASK_FINISH.isoformat(),
        )
        for index, contest_team in enumerate(self.teams[:2]):
            ContestTeam.objects.filter(pk=contest_team.pk).update(tracking_device="device", tracker_device_id="SHARED-1")
        self.make_flight(
            self.teams[1], FIRST + minutes(5), 1, navigation_task=other_task, tracking_device="device", tracker_device_id="SHARED-1"
        )

        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("Other Task" in warning for warning in response.data["warnings"]), response.data["warnings"])


class TestThePreviewChecksEveryTrackerIdOfAFlight(FollowupBase):
    def test_the_copilots_app_id_matching_a_tracker_of_another_task_is_warned_about(self, *_args):
        from display.models import Crew, Person

        copilot = Person.objects.create(first_name="Co", last_name="Pilot", email="co@example.com")
        Person.objects.filter(pk=copilot.pk).update(app_tracking_id="COPILOT-APP-1")
        crew = self.teams[0].team.crew
        Crew.objects.filter(pk=crew.pk).update(member2=copilot)
        ContestTeam.objects.filter(pk=self.teams[0].pk).update(tracking_device="pilot_app_or_copilot_app")
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Other", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        other_task = NavigationTask.create(
            name="Other Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=base.TASK_START.isoformat(),
            finish_time=base.TASK_FINISH.isoformat(),
        )
        # A physical tracker whose id is the copilot's app id, in a flight of a team with another crew and aircraft
        self.make_flight(
            self.teams[1], FIRST + minutes(5), 1, navigation_task=other_task, tracking_device="device", tracker_device_id="COPILOT-APP-1"
        )

        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("Other Task" in warning for warning in response.data["warnings"]), response.data["warnings"])


class TestTrackerIdentityMirrorsTheTrackerIdsOfEachMode(FollowupBase):
    def ids(self, mode):
        from display.models import Crew, Person

        pilot = self.teams[1].team.crew.member1
        copilot = Person.objects.filter(email="c3@example.com").first() or Person.objects.create(
            first_name="C", last_name="P", email="c3@example.com"
        )
        Person.objects.filter(pk=pilot.pk).update(app_tracking_id="PILOT-APP-3")
        Person.objects.filter(pk=copilot.pk).update(app_tracking_id="COPILOT-APP-3")
        Crew.objects.filter(pk=self.teams[1].team.crew.pk).update(member2=copilot)
        flight = self.make_flight(self.teams[1], FIRST + minutes(5), 1, tracking_device="device", tracker_device_id="PHYS-3")
        Contestant.objects.filter(pk=flight.pk).update(tracking_device=mode)
        return Contestant.objects.get(pk=flight.pk)

    def matches(self, flight, tracker_id):
        from display.models.contestant import tracker_identity_q

        return Contestant.objects.filter(tracker_identity_q([tracker_id], flight.tracking_service), pk=flight.pk).exists()

    def test_each_mode_matches_exactly_the_ids_it_reports(self, *_args):
        for mode in ("device", "pilot_app", "copilot_app", "pilot_app_or_copilot_app"):
            with self.subTest(mode=mode):
                flight = self.ids(mode)
                reported = set(flight.get_tracker_ids())
                for tracker_id in ("PHYS-3", "PILOT-APP-3", "COPILOT-APP-3"):
                    self.assertEqual(tracker_id in reported, self.matches(flight, tracker_id), (mode, tracker_id, reported))
                Contestant.objects.filter(pk=flight.pk).delete()


class TestTheOtherFlightsAppIdMatchesThePlannedPhysicalTracker(FollowupBase):
    def test_a_physical_tracker_id_that_is_the_app_id_of_the_other_flights_copilot_is_warned_about(self, *_args):
        from display.models import Crew, Person

        copilot = Person.objects.create(first_name="Co", last_name="Pilot", email="co2@example.com")
        Person.objects.filter(pk=copilot.pk).update(app_tracking_id="COPILOT-APP-2")
        Crew.objects.filter(pk=self.teams[1].team.crew.pk).update(member2=copilot)
        self.teams[1].team.crew.refresh_from_db()
        ContestTeam.objects.filter(pk=self.teams[0].pk).update(tracking_device="device", tracker_device_id="COPILOT-APP-2")
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Other", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        other_task = NavigationTask.create(
            name="Other Task",
            original_scorecard=self.scorecard,
            contest=self.contest,
            route=route,
            start_time=base.TASK_START.isoformat(),
            finish_time=base.TASK_FINISH.isoformat(),
        )
        self.make_flight(self.teams[1], FIRST + minutes(5), 1, navigation_task=other_task, tracking_device="copilot_app")

        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("Other Task" in warning for warning in response.data["warnings"]), response.data["warnings"])


class TestGateTimesThatACallerSubmits(FollowupBase):
    def make(self):
        flight = self.make_flight(self.teams[0], FIRST + minutes(60), 1)
        return Contestant.objects.get(pk=flight.pk)

    def move(self, flight, delta):
        flight.takeoff_time += delta
        flight.tracker_start_time += delta
        flight.finished_by_time += delta

    def test_times_nobody_submitted_follow_the_take_off(self, *_args):
        flight = self.make()
        flight.gate_times = {}
        flight.save()
        stored = dict(Contestant.objects.get(pk=flight.pk).predefined_gate_times)
        flight = Contestant.objects.get(pk=flight.pk)
        self.move(flight, minutes(25))
        flight.save()
        after = Contestant.objects.get(pk=flight.pk).predefined_gate_times
        self.assertEqual({gate: moment + minutes(25) for gate, moment in stored.items()}, after)

    def test_submitted_times_are_kept_when_a_flight_order_field_changes(self, *_args):
        flight = self.make()
        last = self.navigation_task.route.waypoints[-1].name
        chosen = FIRST + minutes(300)
        self.move(flight, minutes(25))
        flight.gate_times = {last: chosen}
        flight.save()
        self.assertEqual(chosen, Contestant.objects.get(pk=flight.pk).predefined_gate_times[last])

    def test_submitted_times_that_equal_the_stored_ones_are_not_moved_along(self, *_args):
        flight = self.make()
        flight.gate_times = {}
        flight.save()
        flight = Contestant.objects.get(pk=flight.pk)
        stored = dict(flight.predefined_gate_times)
        self.move(flight, minutes(25))
        flight.gate_times = dict(stored)  # the caller sends the times it has, with a new take-off time
        flight.save()
        self.assertEqual(stored, Contestant.objects.get(pk=flight.pk).predefined_gate_times)

    def test_the_gate_times_of_an_adaptive_start_flight_that_has_not_started_do_not_follow_the_take_off(self, *_args):
        flight = self.make()
        Contestant.objects.filter(pk=flight.pk).update(adaptive_start=True)
        flight = Contestant.objects.get(pk=flight.pk)
        flight.gate_times = {}
        flight.save()
        flight = Contestant.objects.get(pk=flight.pk)
        stored = dict(flight.predefined_gate_times)
        self.move(flight, minutes(25))
        flight.save()
        after = Contestant.objects.get(pk=flight.pk).predefined_gate_times
        self.assertTrue(stored)
        self.assertEqual(stored, after)  # neither moved along nor thrown away

    def test_a_change_of_only_the_submitted_gate_times_removes_the_flight_order(self, *_args):
        from display.models import EmailMapLink

        flight = self.make()
        last = self.navigation_task.route.waypoints[-1].name
        EmailMapLink.objects.create(contestant=flight, orders=b"order")
        flight = Contestant.objects.get(pk=flight.pk)
        flight.gate_times = {last: FIRST + minutes(300)}
        flight.save()
        self.assertFalse(EmailMapLink.objects.filter(contestant=flight).exists())

    def test_submitting_the_stored_gate_times_again_keeps_the_flight_order(self, *_args):
        from display.models import EmailMapLink

        flight = self.make()
        flight.gate_times = {}
        flight.save()
        flight = Contestant.objects.get(pk=flight.pk)
        EmailMapLink.objects.create(contestant=flight, orders=b"order")
        flight.gate_times = dict(flight.predefined_gate_times)
        flight.save()
        self.assertTrue(EmailMapLink.objects.filter(contestant=flight).exists())

    def test_an_explicit_clear_still_clears(self, *_args):
        flight = self.make()
        last = self.navigation_task.route.waypoints[-1].name
        flight.gate_times = {last: FIRST + minutes(400)}  # an override that must not survive the clear
        flight.save()
        flight = Contestant.objects.get(pk=flight.pk)
        self.move(flight, minutes(25))
        flight.predefined_gate_times = None
        flight.save()
        # Worked out again on the next read, for the new time: not the override, not the old times moved along
        fresh = Contestant.objects.get(pk=flight.pk)
        # What is stored is neither the override nor the old time moved along (the publication after the save already works the
        # times out again for the new take-off)
        stored = fresh.predefined_gate_times[last]
        self.assertNotEqual(FIRST + minutes(425), stored)
        self.assertNotEqual(FIRST + minutes(400), stored)
        self.assertEqual(stored, fresh.gate_times[last])

    def test_the_api_keeps_gate_times_sent_with_a_new_time(self, *_args):
        flight = self.make()
        last = self.navigation_task.route.waypoints[-1].name
        chosen = (FIRST + minutes(300)).replace(second=0, microsecond=0)
        url = reverse(
            "contestants-detail",
            kwargs={"contest_pk": self.contest.pk, "navigationtask_pk": self.navigation_task.pk, "pk": flight.pk},
        )

        response = self.client.patch(
            url,
            {
                "takeoff_time": (flight.takeoff_time + minutes(25)).isoformat(),
                "tracker_start_time": (flight.tracker_start_time + minutes(25)).isoformat(),
                "gate_times": {last: chosen.isoformat()},
            },
            format="json",
        )

        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(chosen, Contestant.objects.get(pk=flight.pk).predefined_gate_times[last])


class TestHasFlownThroughAnUploadedTrack(FollowupBase):
    def test_a_flight_with_only_an_uploaded_track_is_marked(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(10), 1)
        ContestantUploadedTrack.objects.create(contestant=flight, track=[])
        idle = self.make_flight(self.teams[1], FIRST + minutes(60), 2)

        url = reverse("navigationtasks-detail", kwargs={"contest_pk": self.contest.pk, "pk": self.navigation_task.pk})
        flown = {c["id"]: c["has_flown"] for c in self.client.get(url).json()["contestant_set"]}

        self.assertEqual({flight.pk: True, idle.pk: False}, flown)


class TestABookingOnARouteWithoutTimedGates(FollowupBase):
    def book(self, adaptive):
        starting_point = FIRST + minutes(200)
        with patch.object(Contestant, "flight_duration", new_callable=PropertyMock, return_value=None):
            flight = create_self_managed_contestant(
                self.navigation_task, self.teams[0], starting_point, adaptive_start=adaptive, wind_speed=0, wind_direction=0
            )
        return starting_point, flight

    def test_the_landing_allowance_is_still_allowed_for(self, *_args):
        starting_point, flight = self.book(False)
        allowance = minutes(self.navigation_task.minutes_to_landing)
        self.assertEqual(starting_point + allowance + minutes(tracking_window.FINISH_MARGIN_MINUTES), flight.finished_by_time)

    def test_the_same_with_an_adaptive_start(self, *_args):
        starting_point, flight = self.book(True)
        allowance = minutes(self.navigation_task.minutes_to_landing)
        self.assertEqual(
            starting_point + minutes(60) + allowance + minutes(tracking_window.FINISH_MARGIN_MINUTES), flight.finished_by_time
        )
