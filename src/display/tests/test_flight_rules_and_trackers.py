"""
The rules a scheduling run keeps, as the scheduling page uses them after a flight was moved by hand (check_flight_rules), and
that every tracker a flight uses counts (a crew tracked on both phones), and that a locked flight with seconds in its take-off
time keeps the aircraft until it really lands. Fixed dates only (NOW, FIRST).
"""

import datetime
from unittest import TestCase

from django.urls import reverse
from rest_framework import status

from display.contestant_scheduling.contestant_scheduler import Solver, TeamDefinition
from display.models import Aeroplane, ContestantTaskConfiguration, ContestTeam, Crew, Person, Team
from display.tests import test_schedule_contestants_safety as base
from display.utilities.tracking_definitions import TRACKING_COPILOT, TRACKING_DEVICE, TRACKING_PILOT_AND_COPILOT

FIRST = base.FIRST
minutes = base.minutes
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


class TestTrackersOfADefinition(TestCase):
    def test_a_flight_uses_every_tracker_it_lists(self):
        a = TeamDefinition(
            1, 30, "phone-a", "traccar", "LN-A", 1, None, False, None, tracker_ids=["phone-a", "phone-b"]
        )
        b = TeamDefinition(2, 30, "phone-b", "traccar", "LN-B", 2, None, False, None)
        c = TeamDefinition(3, 30, "phone-c", "traccar", "LN-C", 3, None, False, None)
        self.assertEqual("phone-b", a.shared_tracker(b))
        self.assertIsNone(a.shared_tracker(c))

    def test_the_solver_keeps_two_flights_that_share_a_second_tracker_apart(self):
        a = TeamDefinition(
            1, 30, "phone-a", "traccar", "LN-A", 1, None, False, None, tracker_ids=["phone-a", "phone-b"]
        )
        b = TeamDefinition(2, 30, "phone-b", "traccar", "LN-B", 2, None, False, None)
        solver = Solver(
            NOW,
            [a, b],
            minimum_start_interval=0,
            minimum_finish_interval=0,
            tracker_switch_time=15,
            aircraft_switch_time=0,
        )
        solver.schedule_teams()
        first, second = sorted([a, b], key=lambda t: t.start_slot)
        self.assertGreaterEqual(second.start_slot - first.start_slot, 30 + 15)

    def test_a_tracker_id_that_is_not_set_is_not_a_shared_tracker(self):
        a = TeamDefinition(1, 30, "phone-a", "traccar", "LN-A", 1, 5, False, None, tracker_ids=["phone-a", ""])
        b = TeamDefinition(2, 30, "phone-b", "traccar", "LN-B", 2, 6, False, None, tracker_ids=["phone-b", ""])
        self.assertIsNone(a.shared_tracker(b))


class TestTheStoredPlanIsForTheSameTrackers(TestCase):
    def test_a_second_tracker_makes_it_another_problem(self):
        from display.contestant_scheduling.schedule_contestants import _solution_key

        one = TeamDefinition(1, 30, "phone-a", "traccar", "LN-A", 1, 5, False, None, tracker_ids=["phone-a", ""])
        both = TeamDefinition(1, 30, "phone-a", "traccar", "LN-A", 1, 5, False, None, tracker_ids=["phone-a", "phone-x"])
        same = TeamDefinition(1, 30, "phone-a", "traccar", "LN-A", 1, 5, False, None, tracker_ids=["phone-a", ""])
        self.assertNotEqual(_solution_key([one], [1]), _solution_key([both], [1]))
        self.assertEqual(_solution_key([one], [1]), _solution_key([same], [1]))


class TestLockedFlightWithSecondsStaysExact(TestCase):
    def test_a_locked_flight_at_ten_thirty_seconds_keeps_the_aircraft_until_it_lands(self):
        locked = TeamDefinition(
            1, 30, "t1", "traccar", "LN-A", 1, None, True, NOW + datetime.timedelta(seconds=30), label="Locked"
        )
        after = TeamDefinition(2, 30, "t2", "traccar", "LN-A", 2, None, True, NOW + minutes(30), label="After")
        solver = Solver(
            NOW,
            [locked, after],
            minimum_start_interval=0,
            minimum_finish_interval=0,
            aircraft_switch_time=0,
            crew_switch_time=0,
        )
        # It lands at 10:30:30; the other takes off at 10:30:00 with the same aircraft
        conflicts = solver.describe_locked_conflicts()
        self.assertEqual(1, len(conflicts), conflicts)
        self.assertIn("aircraft LN-A", conflicts[0])


class TestTrackerIdsOfAContestTeam(base.SchedulingSafetyBase):
    def test_a_pilot_and_copilot_team_has_both_phones_like_the_flight_made_from_it(self, *_args):
        pilot = Person.objects.create(
            first_name="P", last_name="One", email="p1@example.com", app_tracking_id="app-pilot"
        )
        copilot = Person.objects.create(
            first_name="C", last_name="Two", email="c1@example.com", app_tracking_id="app-copilot"
        )
        team = Team.objects.create(
            crew=Crew.objects.create(member1=pilot, member2=copilot),
            aeroplane=Aeroplane.objects.create(registration="LN-PC"),
        )
        contest_team = ContestTeam.objects.create(
            contest=self.contest, team=team, air_speed=70, tracking_device=TRACKING_PILOT_AND_COPILOT
        )
        self.assertEqual([pilot.app_tracking_id, copilot.app_tracking_id], contest_team.get_tracker_ids())
        self.assertEqual(pilot.app_tracking_id, contest_team.get_tracker_id())
        flight = self.make_flight(contest_team, FIRST, 1, tracking_device=TRACKING_PILOT_AND_COPILOT)
        self.assertEqual(flight.get_tracker_ids(), contest_team.get_tracker_ids())

    def test_a_device_and_a_copilot_team(self, *_args):
        device = self.teams[0]
        device.tracking_device, device.tracker_device_id = TRACKING_DEVICE, "dev-7"
        self.assertEqual(["dev-7"], device.get_tracker_ids())
        copilot = Person.objects.create(
            first_name="C", last_name="Two", email="c2@example.com", app_tracking_id="app-c2"
        )
        team = Team.objects.create(
            crew=Crew.objects.create(member1=device.team.crew.member1, member2=copilot),
            aeroplane=Aeroplane.objects.create(registration="LN-CP"),
        )
        contest_team = ContestTeam.objects.create(
            contest=self.contest, team=team, air_speed=70, tracking_device=TRACKING_COPILOT
        )
        self.assertEqual([copilot.app_tracking_id], contest_team.get_tracker_ids())


class TestSchedulerKeepsBothPhonesApart(base.SchedulingSafetyBase):
    def test_a_run_separates_two_teams_that_share_the_copilots_phone(self, *_args):
        shared_phone = Person.objects.create(
            first_name="S", last_name="Phone", email="s@example.com", app_tracking_id="app-shared"
        )
        teams = []
        for index in (1, 2):
            pilot = Person.objects.create(
                first_name=f"Pi{index}",
                last_name="Lot",
                email=f"pi{index}@example.com",
                app_tracking_id=f"app-pilot-{index}",
            )
            team = Team.objects.create(
                crew=Crew.objects.create(member1=pilot, member2=shared_phone),
                aeroplane=Aeroplane.objects.create(registration=f"LN-SH{index}"),
            )
            teams.append(
                ContestTeam.objects.create(
                    contest=self.contest, team=team, air_speed=70, tracking_device=TRACKING_PILOT_AND_COPILOT
                )
            )
        response = self.post(
            contest_teams=[ct.pk for ct in teams],
            minutes_between_contestants_at_start=1,
            minutes_for_aircraft_switch=0,
            minutes_for_crew_switch=0,
            minutes_for_tracker_switch=30,
            tracker_lead_time_minutes=5,
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        flights = sorted(self.navigation_task.contestant_set.all(), key=lambda c: c.takeoff_time)
        gap = (flights[1].takeoff_time - flights[0].takeoff_time).total_seconds() / 60
        duration = (flights[0].finished_by_time - flights[0].takeoff_time).total_seconds() / 60
        # The second takes off after the first has landed and the tracker switch time has passed (the shared phone is the
        # co-pilot's: the first tracker id of both teams is different)
        self.assertGreaterEqual(gap, duration - 5 + 30 - 1)


class TestCheckFlightRulesEndpoint(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.check_url = reverse(
            "navigationtasks-check-flight-rules", kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id}
        )
        self.close = self.make_flight(self.teams[0], FIRST, 1)
        self.too_close = self.make_flight(self.teams[1], FIRST + minutes(2), 2)
        self.fine = self.make_flight(self.teams[2], FIRST + minutes(180), 3)

    def check(self, **body):
        return self.client.post(self.check_url, body, format="json")

    def test_two_flights_too_close_are_reported_with_the_rule(self, *_args):
        response = self.check(minutes_between_contestants_at_start=5)
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        conflicts = response.json()["conflicts"]
        self.assertEqual([{self.close.pk, self.too_close.pk}], [set(c["contestants"]) for c in conflicts])
        self.assertIn("start interval is 5 minutes", conflicts[0]["message"])

    def test_the_answer_can_be_limited_to_one_flight(self, *_args):
        self.assertEqual([], self.check(contestant=self.fine.pk).json()["conflicts"])
        self.assertEqual(1, len(self.check(contestant=self.too_close.pk).json()["conflicts"]))

    def test_nothing_is_changed(self, *_args):
        before = self.snapshot()
        self.check()
        self.assertEqual(before, self.snapshot())

    def test_it_needs_the_permission_to_change_the_contest(self, *_args):
        from django.contrib.auth import get_user_model
        from guardian.shortcuts import assign_perm

        viewer = get_user_model().objects.create(email="viewer-only@example.com")
        assign_perm("view_contest", viewer, self.contest)
        self.client.force_login(viewer)
        self.assertEqual(status.HTTP_403_FORBIDDEN, self.check().status_code)
        self.client.logout()
        self.assertIn(self.check().status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_bad_settings_are_a_readable_400(self, *_args):
        response = self.check(minutes_between_contestants_at_start=-3)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn("minutes_between_contestants_at_start", response.json())


class TestCheckUsesTheFlightsOwnLanding(base.SchedulingSafetyBase):
    """A flight with a compiled configuration (declared period) lasts until its own landing, not the route's duration."""

    def setUp(self):
        super().setUp()
        self.check_url = reverse(
            "navigationtasks-check-flight-rules", kwargs={"contest_pk": self.contest.id, "pk": self.navigation_task.id}
        )
        self.first = self.make_flight(self.teams[0], FIRST, 1)
        self.second = self.make_flight(self.teams[1], FIRST + minutes(10), 2)

    def declare_landing(self, flight, landing):
        route = self.navigation_task.route
        if route.landing_gates:
            gate = route.landing_gates[0].name
            value = landing
        else:
            gate = route.waypoints[-1].name
            value = landing - minutes(self.navigation_task.minutes_to_landing)
        ContestantTaskConfiguration.objects.create(
            contestant=flight,
            task_subtype="contract_navigation",
            is_valid=True,
            declaration_payload={"declared": True},
            compiled_gate_times_payload={gate: value.isoformat()},
        )

    def check(self):
        response = self.client.post(
            self.check_url,
            {"minutes_between_contestants_at_start": 5, "minutes_between_contestants_at_finish": 20},
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        return response.json()["conflicts"]

    def test_different_declared_periods_give_the_finish_gap_they_really_have(self, *_args):
        self.declare_landing(self.first, FIRST + minutes(30))
        self.declare_landing(self.second, FIRST + minutes(60))
        # 30 minutes between the landings; the route's equal durations would make it 10 and report a clash
        self.assertEqual([], self.check())

    def test_the_reversed_periods_are_overtaking(self, *_args):
        self.declare_landing(self.first, FIRST + minutes(60))
        self.declare_landing(self.second, FIRST + minutes(30))
        conflicts = self.check()
        self.assertEqual(1, len(conflicts), conflicts)
        self.assertIn("opposite order", conflicts[0]["message"])

    def test_an_adaptive_flight_that_has_not_started_keeps_the_route_duration(self, *_args):
        # Its compiled times are placeholders counted from midnight, not a landing
        type(self.first).objects.filter(pk=self.first.pk).update(adaptive_start=True)
        self.declare_landing(self.first, FIRST.replace(hour=0, minute=40))
        self.declare_landing(self.second, FIRST + minutes(60))
        from display.contestant_scheduling import schedule_contestants as sc

        flight = type(self.first).objects.get(pk=self.first.pk)
        definition = sc._fixed_definition(self.navigation_task, flight, {}, False, own_landing=True)
        self.assertGreater(definition.flight_time, 1)
