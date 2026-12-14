"""
Which phones belong to a flight, for each tracking device: "pilot's app" is the pilot's phone (crew member1) only, "copilot's
app" the co-pilot's only, "pilot's or copilot's app" either of them (locked onto the first that sends), "device" the
physical tracker. The same answer for the live position processor, the recalculation from Traccar, the termination of
concurrent flights and the scheduler.
"""

import datetime
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

import position_processor_process
from display.contestant_scheduling.schedule_contestants import _effective_tracker_ids, _Flight
from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, Contestant, ContestTeam, Crew, NavigationTask, Person, Route, Team
from display.utilities.tracking_definitions import (
    TRACKING_COPILOT,
    TRACKING_DEVICE,
    TRACKING_PILOT,
    TRACKING_PILOT_AND_COPILOT,
)
from traccar_facade import Traccar
from utilities.mock_utilities import TraccarMock


class PhoneMembershipTestCase(TestCase):
    def setUp(self):
        for target in ("display.models.contestant.get_traccar_instance", "display.signals.get_traccar_instance"):
            patcher = patch(target, return_value=TraccarMock)
            patcher.start()
            self.addCleanup(patcher.stop)
        position_processor_process.contestant_cache.clear()
        self.addCleanup(position_processor_process.contestant_cache.clear)
        self.now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Cup", start_time=self.now, finish_time=self.now + datetime.timedelta(days=1)
        )
        self.task = NavigationTask.create(
            name="Task",
            original_scorecard=get_default_scorecard(),
            start_time=self.now - datetime.timedelta(hours=1),
            finish_time=self.now + datetime.timedelta(days=1),
            route=Route.objects.create(name="Route"),
            contest=self.contest,
        )
        self.pilot = Person.objects.create(first_name="Pi", last_name="Lot", email="pilot@example.com")
        self.copilot = Person.objects.create(first_name="Co", last_name="Pilot", email="copilot@example.com")
        self.team = Team.objects.create(
            crew=Crew.objects.create(member1=self.pilot, member2=self.copilot),
            aeroplane=Aeroplane.objects.create(registration="LN-PHO"),
        )

    def make_contestant(self, tracking_device, number=1, team=None, start=None, finish=None):
        contestant = Contestant.objects.create(
            team=team or self.team,
            navigation_task=self.task,
            tracking_device=tracking_device,
            tracker_device_id="hardware-1" if tracking_device == TRACKING_DEVICE else "",
            contestant_number=number,
            tracker_start_time=start or self.now - datetime.timedelta(minutes=30),
            takeoff_time=self.now + datetime.timedelta(minutes=10),
            finished_by_time=finish or self.now + datetime.timedelta(hours=2),
        )
        cache.delete(f"latest_tracking_device_{contestant.pk}")
        self.addCleanup(cache.delete, f"latest_tracking_device_{contestant.pk}")
        return contestant

    def find(self, device):
        """The flights the live position processor gives a position from [device] to."""
        position_processor_process.contestant_cache.clear()
        return [c for c, _ in position_processor_process.cached_find_contestant(device, self.now)]

    def requested_traccar_devices(self, contestant) -> list:
        """The Traccar devices a recalculation of [contestant] from Traccar fetches positions for."""
        traccar = Traccar("http", "traccar.invalid", "user", "password")
        traccar.unique_id_map = {
            self.pilot.app_tracking_id: 11,
            self.copilot.app_tracking_id: 22,
            self.pilot.simulator_tracking_id: 33,
            self.copilot.simulator_tracking_id: 44,
            "hardware-1": 55,
        }
        with (
            patch("display.models.contestant.get_traccar_instance", return_value=traccar),
            patch.object(Traccar, "get_device_map"),
            patch.object(Traccar, "get_positions_for_device_id", return_value=[]) as fetch,
        ):
            contestant.get_traccar_track()
        return [call.args[0] for call in fetch.call_args_list]

    def contest_team(self, tracking_device):
        return ContestTeam.objects.create(
            contest=self.contest,
            team=self.team,
            air_speed=70,
            tracking_device=tracking_device,
            tracker_device_id="hardware-1" if tracking_device == TRACKING_DEVICE else "",
        )


class TestPilotApp(PhoneMembershipTestCase):
    def test_only_the_pilots_phone_belongs_to_the_flight(self):
        contestant = self.make_contestant(TRACKING_PILOT)
        self.assertEqual([self.pilot.app_tracking_id], contestant.get_tracker_ids())
        self.assertEqual([self.pilot.simulator_tracking_id], contestant.get_simulator_tracker_ids())

    def test_a_position_from_the_copilots_phone_is_not_used(self):
        contestant = self.make_contestant(TRACKING_PILOT)
        self.assertEqual([contestant], self.find(self.pilot.app_tracking_id))
        self.assertEqual([], self.find(self.copilot.app_tracking_id))

    def test_a_recalculation_from_traccar_requests_only_the_pilots_phone(self):
        contestant = self.make_contestant(TRACKING_PILOT)
        self.assertEqual([11], self.requested_traccar_devices(contestant))

    def test_the_copilot_starting_a_flight_of_their_own_does_not_end_it(self):
        flight = self.make_contestant(TRACKING_PILOT)
        own_team = Team.objects.create(crew=Crew.objects.create(member1=self.copilot), aeroplane=self.team.aeroplane)
        own = self.make_contestant(TRACKING_PILOT, number=2, team=own_team, start=self.now)
        own.terminate_concurrent_contestants(self.now)
        flight.refresh_from_db()
        self.assertGreater(flight.finished_by_time, self.now)

    def test_the_scheduler_counts_only_the_pilots_phone(self):
        contest_team = self.contest_team(TRACKING_PILOT)
        self.assertEqual([self.pilot.app_tracking_id], contest_team.get_tracker_ids())
        self.assertEqual([self.pilot.app_tracking_id], _effective_tracker_ids(_Flight(contest_team, None, None)))


class TestCopilotApp(PhoneMembershipTestCase):
    def test_only_the_copilots_phone_belongs_to_the_flight(self):
        contestant = self.make_contestant(TRACKING_COPILOT)
        self.assertEqual([self.copilot.app_tracking_id], contestant.get_tracker_ids())
        self.assertEqual([self.copilot.simulator_tracking_id], contestant.get_simulator_tracker_ids())
        self.assertEqual([], self.find(self.pilot.app_tracking_id))
        self.assertEqual([contestant], self.find(self.copilot.app_tracking_id))
        self.assertEqual([22], self.requested_traccar_devices(contestant))

    def test_the_copilots_own_flight_ends_it(self):
        flight = self.make_contestant(TRACKING_COPILOT)
        own_team = Team.objects.create(crew=Crew.objects.create(member1=self.copilot), aeroplane=self.team.aeroplane)
        own = self.make_contestant(TRACKING_PILOT, number=2, team=own_team, start=self.now)
        own.terminate_concurrent_contestants(self.now)
        flight.refresh_from_db()
        self.assertEqual(self.now, flight.finished_by_time)

    def test_the_scheduler_counts_only_the_copilots_phone(self):
        contest_team = self.contest_team(TRACKING_COPILOT)
        self.assertEqual([self.copilot.app_tracking_id], contest_team.get_tracker_ids())
        self.assertEqual([self.copilot.app_tracking_id], _effective_tracker_ids(_Flight(contest_team, None, None)))


class TestPilotOrCopilotApp(PhoneMembershipTestCase):
    def test_both_phones_belong_to_the_flight(self):
        contestant = self.make_contestant(TRACKING_PILOT_AND_COPILOT)
        self.assertEqual([self.pilot.app_tracking_id, self.copilot.app_tracking_id], contestant.get_tracker_ids())
        self.assertEqual(
            [self.pilot.simulator_tracking_id, self.copilot.simulator_tracking_id],
            contestant.get_simulator_tracker_ids(),
        )
        self.assertEqual([11, 22], self.requested_traccar_devices(contestant))

    def test_the_first_phone_that_sends_is_the_one_used(self):
        contestant = self.make_contestant(TRACKING_PILOT_AND_COPILOT)
        self.assertEqual([contestant], self.find(self.copilot.app_tracking_id))
        self.assertEqual([], self.find(self.pilot.app_tracking_id))
        self.assertEqual([contestant], self.find(self.copilot.app_tracking_id))

    def test_the_copilots_own_flight_ends_it(self):
        flight = self.make_contestant(TRACKING_PILOT_AND_COPILOT)
        own_team = Team.objects.create(crew=Crew.objects.create(member1=self.copilot), aeroplane=self.team.aeroplane)
        own = self.make_contestant(TRACKING_PILOT, number=2, team=own_team, start=self.now)
        own.terminate_concurrent_contestants(self.now)
        flight.refresh_from_db()
        self.assertEqual(self.now, flight.finished_by_time)

    def test_the_scheduler_counts_both_phones(self):
        contest_team = self.contest_team(TRACKING_PILOT_AND_COPILOT)
        both = [self.pilot.app_tracking_id, self.copilot.app_tracking_id]
        self.assertEqual(both, contest_team.get_tracker_ids())
        self.assertEqual(both, _effective_tracker_ids(_Flight(contest_team, None, None)))


class TestDevice(PhoneMembershipTestCase):
    def test_only_the_physical_tracker_belongs_to_the_flight(self):
        contestant = self.make_contestant(TRACKING_DEVICE)
        self.assertEqual(["hardware-1"], contestant.get_tracker_ids())
        self.assertEqual([], contestant.get_simulator_tracker_ids())
        self.assertEqual([contestant], self.find("hardware-1"))
        self.assertEqual([], self.find(self.pilot.app_tracking_id))
        self.assertEqual([], self.find(self.copilot.app_tracking_id))
        self.assertEqual([55], self.requested_traccar_devices(contestant))
        contest_team = self.contest_team(TRACKING_DEVICE)
        self.assertEqual(["hardware-1"], contest_team.get_tracker_ids())
        self.assertEqual(["hardware-1"], _effective_tracker_ids(_Flight(contest_team, None, None)))
