"""
Review findings on display.services.person_devices: a stale person must never undo an account anonymisation, the batches
must not starve the people and devices behind failing ones, the synchronous callers pause after a failure, and the internal
mark is not part of any API response.
"""

import datetime

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import Aeroplane, Contest, Contestant, Crew, NavigationTask, Person, Route, Team
from display.services import person_devices
from display.services.account_deletion import _anonymize_person
from display.tests.test_new_person_without_traccar import down, traccar_that, using


def names_sent(traccar):
    """Every device name the facade was asked to create or rename to."""
    names = [call.args[0] for call in traccar.get_or_create_device.call_args_list]
    names += [call.args[0] for call in traccar.update_device_name.call_args_list]
    return names


class HardeningBase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def pending_person(self, email="pending@example.com", first_name="Secret", last_name="Name"):
        with using(down()):
            person = Person.objects.create(first_name=first_name, last_name=last_name, email=email, validated=True)
        self.assertFalse(person.traccar_devices_registered)
        return person


class TestStaleRecoveryDoesNotUndoAnonymisation(HardeningBase):
    def test_the_old_name_is_never_sent_after_the_account_was_anonymised(self):
        stale = self.pending_person()  # the batch has loaded this copy
        with using(down()):
            _anonymize_person(Person.objects.get(pk=stale.pk))  # the deletion, meanwhile (its rename fails: down)
        traccar = traccar_that()
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(stale))
        self.assertTrue(names_sent(traccar))  # the devices are brought to the anonymised name ...
        self.assertFalse([name for name in names_sent(traccar) if "Secret" in name])  # ... never the real one
        self.assertTrue(all(name.startswith("Unknown Unknown") for name in names_sent(traccar)))
        self.assertTrue(Person.objects.get(pk=stale.pk).traccar_devices_registered)

    def test_an_anonymisation_whose_rename_failed_is_repaired_and_only_then_marked(self):
        with using(traccar_that()):
            person = Person.objects.create(first_name="Secret", last_name="Name", email="s@example.com", validated=True)
        self.assertTrue(person.traccar_devices_registered)
        outage = down()
        outage.update_device_name.side_effect = requests.ConnectionError("down")
        with using(outage):
            _anonymize_person(Person.objects.get(pk=person.pk))
        self.assertFalse(Person.objects.get(pk=person.pk).traccar_devices_registered)
        # Recovery itself fails: the mark stays False, so the periodic job tries again
        with using(down()):
            person_devices.register_pending_people()
        self.assertFalse(Person.objects.get(pk=person.pk).traccar_devices_registered)
        # A failed rename: the device is found with the real name, the rename is refused: the mark stays False
        refusing = traccar_that()
        refusing.get_or_create_device.return_value = ({"id": 1, "name": "Secret Name"}, False)
        refusing.update_device_name.return_value = False
        with using(refusing):
            person_devices.register_pending_people()
        self.assertFalse(Person.objects.get(pk=person.pk).traccar_devices_registered)
        self.assertFalse([name for name in names_sent(refusing) if "Secret" in name])
        # Traccar is back, the devices still carry the real name
        traccar = traccar_that()
        traccar.get_or_create_device.return_value = ({"id": 1, "name": "Secret Name"}, False)
        traccar.update_device_name.return_value = True
        with using(traccar):
            person_devices.register_pending_people()
        renamed = [call.args[0] for call in traccar.update_device_name.call_args_list]
        self.assertEqual(renamed, ["Unknown Unknown", "Unknown Unknown simulator"])
        self.assertTrue(Person.objects.get(pk=person.pk).traccar_devices_registered)

    def test_a_person_that_was_renamed_gets_the_current_name_not_the_stale_one(self):
        stale = self.pending_person(first_name="Old")
        Person.objects.filter(pk=stale.pk).update(first_name="Current")
        traccar = traccar_that()
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(stale))
        self.assertTrue(all("Old" not in name for name in names_sent(traccar)))
        self.assertTrue(any("Current" in name for name in names_sent(traccar)))

    def test_a_deleted_person_is_skipped(self):
        stale = self.pending_person()
        Person.objects.filter(pk=stale.pk).delete()
        traccar = traccar_that()
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(stale))
            person_devices.register_pending_people()
        traccar.get_or_create_device.assert_not_called()

    def test_the_healthy_path_is_unchanged(self):
        person = self.pending_person()
        traccar = traccar_that()
        with using(traccar):
            self.assertTrue(person_devices.ensure_person_devices(person))
        self.assertEqual(names_sent(traccar), [str(person), str(person) + " simulator"])
        self.assertTrue(Person.objects.get(pk=person.pk).traccar_devices_registered)


class TestBatchRotation(HardeningBase):
    def failing_traccar(self, bad_ids, error):
        traccar = traccar_that()

        def get_or_create(name, identifier):
            if identifier in bad_ids:
                if error is None:
                    return None, True
                raise error
            return {"id": 1, "name": name}, True

        traccar.get_or_create_device.side_effect = get_or_create
        return traccar

    def setup_three_failing_then_one_healthy(self):
        failing = [self.pending_person(f"fail{i}@example.com") for i in range(3)]
        healthy = self.pending_person("healthy@example.com")
        return {p.app_tracking_id for p in failing}, healthy

    def test_people_refused_one_by_one_do_not_block_the_next(self):
        bad, healthy = self.setup_three_failing_then_one_healthy()
        with using(self.failing_traccar(bad, None)):
            person_devices.register_pending_people()
        self.assertTrue(Person.objects.get(pk=healthy.pk).traccar_devices_registered)

    def test_three_unreachable_failures_do_not_starve_the_healthy_one_for_more_than_two_runs(self):
        bad, healthy = self.setup_three_failing_then_one_healthy()
        traccar = self.failing_traccar(bad, requests.ConnectionError("no"))
        with using(traccar):
            person_devices.register_pending_people()
            first_run_attempts = traccar.get_or_create_device.call_count
            person_devices.register_pending_people()
        self.assertEqual(first_run_attempts, person_devices.CONSECUTIVE_FAILURES_BEFORE_GIVING_UP)
        self.assertTrue(Person.objects.get(pk=healthy.pk).traccar_devices_registered)


class TestTrackerDeviceBatch(HardeningBase):
    def setUp(self):
        super().setUp()
        now = datetime.datetime.now(datetime.timezone.utc)
        self.now = now
        contest = Contest.objects.create(
            name="Trackers", start_time=now, finish_time=now + datetime.timedelta(days=1), location="60, 11"
        )
        self.task = NavigationTask.create(
            name="Trackers task",
            original_scorecard=get_default_scorecard(),
            route=Route.objects.create(name="Trackers route"),
            contest=contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )

    def hardware_contestants(self, count):
        self.hardware_contestants_from(1, count)

    def hardware_contestants_from(self, first, last=None):
        for number in range(first, (last or first) + 1):
            with using(traccar_that()):
                person = Person.objects.create(first_name="T", last_name=str(number), email=f"t{number}@example.com")
                team = Team.objects.create(
                    crew=Crew.objects.create(member1=person),
                    aeroplane=Aeroplane.objects.create(registration=f"LN-T{number}"),
                )
                Contestant.objects.create(
                    team=team,
                    navigation_task=self.task,
                    takeoff_time=self.now + datetime.timedelta(hours=1),
                    finished_by_time=self.now + datetime.timedelta(hours=2),
                    tracker_start_time=self.now + datetime.timedelta(minutes=30),
                    tracker_device_id=f"HW-{number:03d}",
                    tracking_device="device",
                    contestant_number=number,
                )

    def test_every_eligible_device_gets_an_attempt_within_a_bounded_number_of_runs(self):
        self.hardware_contestants(5)
        traccar = traccar_that()
        with using(traccar):
            for _ in range(3):  # 5 devices, 2 attempts per run
                person_devices.ensure_upcoming_tracker_devices(limit=2)
        attempted = {call.args[1] for call in traccar.get_or_create_device.call_args_list}
        self.assertEqual(attempted, {f"HW-{n:03d}" for n in range(1, 6)})

    def test_a_failing_device_on_several_flights_is_attempted_once_per_run(self):
        self.hardware_contestants(1)
        # the same failing device on two more flights
        original = Contestant.objects.get(tracker_device_id="HW-001")
        for number in (2, 3):
            contestant = Contestant.objects.get(pk=original.pk)
            contestant.pk = None
            contestant.contestant_number = number
            contestant.takeoff_time = self.now + datetime.timedelta(hours=number)
            contestant.finished_by_time = self.now + datetime.timedelta(hours=number + 1)
            with using(traccar_that()):
                contestant.save()
        with using(traccar_that()):
            self.hardware_contestants_from(5)  # a healthy device HW-005
        traccar = traccar_that()

        def get_or_create(name, identifier):
            if identifier == "HW-001":
                raise requests.ConnectionError("no")
            return {"id": 1, "name": name}, True

        traccar.get_or_create_device.side_effect = get_or_create
        with using(traccar):
            person_devices.ensure_upcoming_tracker_devices()
        attempted = [call.args[1] for call in traccar.get_or_create_device.call_args_list]
        self.assertEqual(attempted.count("HW-001"), 1)
        self.assertIn("HW-005", attempted)

    def test_remembered_devices_do_not_use_up_the_limit(self):
        self.hardware_contestants(5)
        for number in range(1, 5):  # the first four are known to be fine already
            cache.set(f"traccar-tracker-device-known:HW-{number:03d}", True, 3600)
        traccar = traccar_that()
        with using(traccar):
            person_devices.ensure_upcoming_tracker_devices(limit=1)
        self.assertEqual([call.args[1] for call in traccar.get_or_create_device.call_args_list], ["HW-005"])


class TestSynchronousPause(HardeningBase):
    def test_the_pause_is_checked_after_the_lock_and_written_before_it_is_released(self):
        person = self.pending_person()
        traccar = traccar_that()
        cache.set(f"traccar-person-devices-failed:{person.pk}", True, 60)
        with using(traccar):
            with self.assertNumQueries(0):  # the early check: no lock is even requested
                self.assertEqual(person_devices._attempt(person, synchronous=True), person_devices.PAUSED)
            self.assertEqual(person_devices._attempt(person, synchronous=True), person_devices.PAUSED)
            traccar.get_or_create_device.assert_not_called()
            # the periodic job is not gated by the pause
            self.assertEqual(person_devices._attempt(person), person_devices.OK)
        cache.clear()
        seen = []

        def failing_inside_the_lock(name, identifier):
            raise requests.ConnectionError("down")

        outage = traccar_that()
        outage.get_or_create_device.side_effect = failing_inside_the_lock
        other = self.pending_person("other@example.com")
        with using(outage):
            self.assertEqual(person_devices._attempt(other, synchronous=True), person_devices.UNREACHABLE)
        seen.append(cache.get(f"traccar-person-devices-failed:{other.pk}"))
        self.assertEqual(seen, [True])

    def test_a_failed_attempt_is_not_repeated_by_each_request_for_a_minute(self):
        person = self.pending_person()
        outage = down()
        with using(outage):
            for _ in range(4):
                person_devices.ensure_pending_person_devices([person], lambda: outage)
        self.assertEqual(outage.get_or_create_device.call_count, 1)
        cache.clear()  # the pause is over
        with using(outage):
            person_devices.ensure_pending_person_devices([person], lambda: outage)
        self.assertEqual(outage.get_or_create_device.call_count, 2)

    def test_the_periodic_job_is_not_held_back_by_the_pause(self):
        person = self.pending_person()
        outage = down()
        with using(outage):
            person_devices.ensure_pending_person_devices([person], lambda: outage)
        traccar = traccar_that()
        with using(traccar):
            person_devices.register_pending_people()
        self.assertTrue(Person.objects.get(pk=person.pk).traccar_devices_registered)


class TestTheMarkIsNotExposed(HardeningBase):
    def test_not_in_the_profile_nor_in_the_team_payload(self):
        user = get_user_model().objects.create_user(email="mark@example.com", password="secret")
        Person.objects.create(first_name="M", last_name="Ark", email="mark@example.com", validated=True)
        client = APIClient()
        client.force_authenticate(user)
        with using(traccar_that()):
            profile = client.get("/api/v1/userprofile/retrieve_profile/")
        self.assertEqual(profile.status_code, 200, profile.content)
        self.assertNotIn("traccar_devices_registered", profile.json())
        self.assertIn("app_tracking_id", profile.json())
        from display.serialisers import PersonSerialiser, PersonSerialiserExcludingTracking

        person = Person.objects.get(email="mark@example.com")
        self.assertNotIn("traccar_devices_registered", PersonSerialiser(person).data)
        self.assertNotIn("traccar_devices_registered", PersonSerialiserExcludingTracking(person).data)
