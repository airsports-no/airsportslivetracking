"""
A clash with a flight of another task is reported to a user who may not open that task only as "another flight you do not have
access to": no task name, no contest name, no time. This holds for the scheduling preview and run and for the overlap fields of
the contestants of a task.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from guardian.shortcuts import assign_perm
from rest_framework import status

from display.models import Contest, ContestTeam, Contestant, EditableRoute, NavigationTask
from display.serialisers import ContestantSerialiser
from display.tests import test_schedule_contestants_safety as base

FIRST = base.FIRST
minutes = base.minutes
SECRET_TASK = "Secret Task 42"
SECRET_CONTEST = "Secret Contest 42"


class PrivacyBase(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.other_contest = Contest.objects.create(
            name=SECRET_CONTEST,
            time_zone="Europe/Oslo",
            start_time=base.TASK_START,
            finish_time=base.TASK_FINISH,
            location="60.0,11.0",
            is_public=False,
        )
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Secret", file.readlines()[1:])
            route = editable_route.create_precision_route(True, self.scorecard)
        self.other_task = NavigationTask.create(
            name=SECRET_TASK,
            original_scorecard=self.scorecard,
            contest=self.other_contest,
            route=route,
            start_time=base.TASK_START.isoformat(),
            finish_time=base.TASK_FINISH.isoformat(),
        )
        NavigationTask.objects.filter(pk=self.other_task.pk).update(is_public=False)
        ContestTeam.objects.create(contest=self.other_contest, team=self.teams[0].team, air_speed=70)
        self.stranger = get_user_model().objects.create(email="stranger@example.com")

    def secret_flight(self, **fields):
        values = dict(
            navigation_task=self.other_task,
            team=self.teams[0].team,
            contestant_number=1,
            takeoff_time=FIRST + minutes(5),
            tracker_start_time=FIRST - minutes(10),
            finished_by_time=FIRST + minutes(120),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        values.update(fields)
        return Contestant.objects.create(**values)

    def as_member_of_the_other_contest(self):
        assign_perm("view_contest", self.user, self.other_contest)

    def assertNothingSecret(self, texts):
        joined = " | ".join(texts)
        for secret in (SECRET_TASK, SECRET_CONTEST, "Secret"):
            self.assertNotIn(secret, joined)
        self.assertNotIn("11:05", joined)


class TestTheSchedulingWarningsKeepOtherTasksPrivate(PrivacyBase):
    def test_a_clash_with_a_task_the_user_cannot_open_is_reported_without_naming_it(self, *_args):
        self.secret_flight()
        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        warnings = response.data["warnings"]
        self.assertTrue(any("another flight you do not have access to" in w for w in warnings), warnings)
        self.assertNothingSecret(warnings)

    def test_the_same_holds_for_the_run_itself(self, *_args):
        self.secret_flight()
        plan = self.preview(contest_teams=[self.teams[0].pk])
        response = self.post(contest_teams=[self.teams[0].pk], fingerprint=plan["fingerprint"])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("another flight you do not have access to" in w for w in response.data["warnings"]))
        self.assertNothingSecret(response.data["warnings"])

    def test_a_flight_that_matches_only_by_tracker_is_not_named_either(self, *_args):
        # The case of the preview's tracker match: another crew and aircraft, the same tracker
        ContestTeam.objects.filter(pk=self.teams[0].pk).update(tracking_device="device", tracker_device_id="SHARED-9")
        other_team = self.teams[1].team
        self.secret_flight(
            team=other_team, tracking_device="device", tracker_device_id="SHARED-9", takeoff_time=FIRST + minutes(3)
        )
        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertTrue(any("do not have access" in w for w in response.data["warnings"]), response.data["warnings"])
        self.assertNothingSecret(response.data["warnings"])

    def test_a_user_who_may_open_the_other_task_is_told_which_it_is(self, *_args):
        self.secret_flight()
        self.as_member_of_the_other_contest()
        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])
        self.assertTrue(any(SECRET_TASK in w for w in response.data["warnings"]), response.data["warnings"])


class TestTheOverlapFieldsOfAContestantKeepOtherTasksPrivate(PrivacyBase):
    def contestant(self):
        return self.make_flight(self.teams[0], FIRST + minutes(10), 7)

    def serialiser(self, user):
        context = {"request": SimpleNamespace(user=user)} if user is not None else {}
        return ContestantSerialiser(context=context)

    def test_the_overlapping_tasks_of_a_user_without_access_name_nothing(self, *_args):
        self.secret_flight()
        flight = self.contestant()
        overlaps = self.serialiser(self.user).get_overlapping_tasks(flight)
        self.assertEqual(1, len(overlaps))
        self.assertIsNone(overlaps[0]["task_name"])
        self.assertIsNone(overlaps[0]["task_id"])
        self.assertIsNone(overlaps[0]["contest_id"])
        self.assertFalse(overlaps[0]["visible"])
        self.assertIn("Aircraft collision", overlaps[0]["reason"])

    def test_the_warnings_of_a_user_without_access_name_nothing(self, *_args):
        self.secret_flight()
        flight = self.contestant()
        warnings = [str(w) for w in self.serialiser(self.user).get_overlap_warnings(flight)]
        self.assertTrue(any("do not have access" in w for w in warnings), warnings)
        self.assertNothingSecret(warnings)

    def test_without_a_request_nothing_is_given_away(self, *_args):
        self.secret_flight()
        flight = self.contestant()
        overlaps = self.serialiser(None).get_overlapping_tasks(flight)
        self.assertIsNone(overlaps[0]["task_name"])

    def test_a_user_with_access_sees_the_task(self, *_args):
        self.secret_flight()
        flight = self.contestant()
        self.as_member_of_the_other_contest()
        overlaps = self.serialiser(self.user).get_overlapping_tasks(flight)
        self.assertEqual(SECRET_TASK, overlaps[0]["task_name"])
        self.assertTrue(overlaps[0]["visible"])
        warnings = [str(w) for w in self.serialiser(self.user).get_overlap_warnings(flight)]
        self.assertTrue(any(SECRET_TASK in w for w in warnings), warnings)

    def test_a_stranger_to_both_contests_sees_nothing_of_the_other_task(self, *_args):
        self.secret_flight()
        flight = self.contestant()
        overlaps = self.serialiser(self.stranger).get_overlapping_tasks(flight)
        self.assertIsNone(overlaps[0]["task_name"])

    def test_a_name_with_markup_is_escaped_in_the_html_warning(self, *_args):
        # The task detail renders these warnings as HTML: whatever a pilot has entered as a name must not become markup
        person = self.teams[0].team.crew.member1
        person.first_name = "<img src=x onerror=alert(1)>"
        person.save()
        self.secret_flight()
        flight = self.contestant()
        warnings = [str(w) for w in self.serialiser(self.user).get_overlap_warnings(flight)]
        self.assertTrue(any("do not have access" in w for w in warnings), warnings)
        joined = " | ".join(warnings)
        self.assertNotIn("<img", joined)
        self.assertIn("&lt;img src=x", joined)

    def test_the_scheduling_response_gives_a_name_with_markup_as_plain_text(self, *_args):
        # The scheduling page renders warnings as text nodes, so they are not HTML-escaped on the server (that would show "&lt;")
        person = self.teams[0].team.crew.member1
        person.first_name = "<b>Bold</b>"
        person.save()
        self.secret_flight()
        response = self.post(dry_run=True, contest_teams=[self.teams[0].pk])
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertNothingSecret(response.data["warnings"])
        self.assertNotIn("&lt;", " ".join(response.data["warnings"]))
