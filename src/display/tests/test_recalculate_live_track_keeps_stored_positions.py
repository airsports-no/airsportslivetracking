"""
"Recalculate live track" (playback_tools.playback.recalculate_live_contestant) used to delete the stored positions and
the uploaded track before loading the track from Traccar again: a flight whose track was uploaded, or that Traccar had
no positions for, was left without a track. Now an uploaded flight is replayed from the upload, and otherwise nothing is
changed unless the tracker returns positions (the views refuse before they send the task; see
test_contestant_calculator_lifecycle_rest_actions).
"""

import datetime
from unittest.mock import MagicMock, patch

from rest_framework.test import APITestCase

from display.default_scorecards.default_scorecard_fai_precision_2020 import get_default_scorecard
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestantReceivedPosition,
    ContestantUploadedTrack,
    Crew,
    NavigationTask,
    Person,
    Route,
    Team,
)
from display.tests.test_termination_request_lifetime import preserve_termination_request
from playback_tools import playback
from utilities.mock_utilities import TraccarMock


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestRecalculateLiveTrackKeepsStoredPositions(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        now = datetime.datetime.now(datetime.timezone.utc)
        self.contest = Contest.objects.create(
            name="Recalculate Live Track Contest",
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
            location="60, 11",
        )
        self.navigation_task = NavigationTask.create(
            name="Recalculate Live Track Task",
            original_scorecard=get_default_scorecard(),
            route=Route.objects.create(name="Route"),
            contest=self.contest,
            start_time=now,
            finish_time=now + datetime.timedelta(days=1),
        )
        crew = Crew.objects.create(
            member1=Person.objects.create(first_name="A", last_name="B", email="recalc-live@example.com")
        )
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration="LN-RLT"))
        self.contestant = Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now - datetime.timedelta(hours=2),
            finished_by_time=now - datetime.timedelta(hours=1),
            tracker_start_time=now - datetime.timedelta(hours=3),
            tracker_device_id="test_device",
            contestant_number=1,
        )
        preserve_termination_request(self, self.contestant.pk)
        self.stored_time = now - datetime.timedelta(minutes=90)
        ContestantReceivedPosition.objects.create(
            contestant=self.contestant, time=self.stored_time, latitude=60.5, longitude=11.5
        )

    def recalculate(self, traccar_track=None, traccar_error=None, recalculate=None):
        """
        Runs the recalculation with the calculator and its queue replaced: returns the positions given to the
        calculator (None when it was not started) and the mock of the Traccar fetch.
        """
        queued = []
        queue = MagicMock()
        queue.append.side_effect = queued.append
        get_traccar_track = MagicMock(return_value=traccar_track or [], side_effect=traccar_error)
        with (
            patch.object(playback, "ContestantProcessor") as processor_class,
            patch.object(playback, "cancel_termination_request"),
            patch.object(playback, "RedisQueue", return_value=queue),
            patch.object(Contestant, "get_traccar_track", get_traccar_track),
        ):
            contestant = Contestant.objects.get(pk=self.contestant.pk)
            (recalculate or playback.recalculate_live_contestant)(contestant)
        if not processor_class.called:
            return None, get_traccar_track
        self.assertTrue(processor_class.call_args.kwargs["recalculate"])
        return [position for position in queued if position is not None], get_traccar_track

    def test_an_uploaded_track_is_recalculated_from_the_upload_and_kept(self, *args):
        # The upload is complete by definition; the stored positions may be only a part of it
        ContestantUploadedTrack.objects.create(contestant=self.contestant, track=[{"latitude": 1, "longitude": 2}])

        queued, get_traccar_track = self.recalculate(traccar_track=[{"latitude": 70, "longitude": 20}])

        get_traccar_track.assert_not_called()
        self.assertEqual([{"latitude": 1, "longitude": 2}], queued)
        self.assertTrue(ContestantUploadedTrack.objects.filter(contestant=self.contestant).exists())

    def test_a_failed_request_is_not_taken_for_a_flight_without_positions(self, *args):
        _, get_traccar_track = self.recalculate(traccar_track=[])

        get_traccar_track.assert_called_once_with(raise_on_failure=True)

    def test_without_positions_from_the_tracker_nothing_is_changed(self, *args):
        finished_by_time = Contestant.objects.get(pk=self.contestant.pk).finished_by_time

        queued, get_traccar_track = self.recalculate(traccar_track=[])

        get_traccar_track.assert_called_once()
        self.assertIsNone(queued)
        self.assertEqual(1, ContestantReceivedPosition.objects.filter(contestant=self.contestant).count())
        self.assertEqual(finished_by_time, Contestant.objects.get(pk=self.contestant.pk).finished_by_time)

    def test_a_failed_fetch_from_the_tracker_deletes_nothing(self, *args):
        with self.assertRaises(ConnectionError):
            self.recalculate(traccar_error=ConnectionError("Traccar is down"))

        self.assertEqual(1, ContestantReceivedPosition.objects.filter(contestant=self.contestant).count())

    def test_positions_from_the_tracker_are_recalculated(self, *args):
        position = {"deviceId": "test_device", "latitude": 70, "longitude": 20}

        queued, get_traccar_track = self.recalculate(traccar_track=[position])

        get_traccar_track.assert_called_once()
        self.assertEqual([position], queued)
        # Not deleted before the calculator starts: its reset (recalculate=True) replaces them
        self.assertEqual(1, ContestantReceivedPosition.objects.filter(contestant=self.contestant).count())

    def test_with_new_start_time_the_stored_positions_are_replayed_without_the_tracker(self, *args):
        queued, get_traccar_track = self.recalculate(
            traccar_track=[{"latitude": 70, "longitude": 20}],
            recalculate=playback.recalculate_from_existing_positions_sync,
        )

        get_traccar_track.assert_not_called()
        self.assertEqual([(60.5, 11.5)], [(p["latitude"], p["longitude"]) for p in queued])

    def test_with_new_start_time_an_uploaded_track_is_replayed_from_the_upload(self, *args):
        ContestantUploadedTrack.objects.create(contestant=self.contestant, track=[{"latitude": 1, "longitude": 2}])

        queued, _ = self.recalculate(recalculate=playback.recalculate_from_existing_positions_sync)

        self.assertEqual([{"latitude": 1, "longitude": 2}], queued)
        self.assertTrue(ContestantUploadedTrack.objects.filter(contestant=self.contestant).exists())
