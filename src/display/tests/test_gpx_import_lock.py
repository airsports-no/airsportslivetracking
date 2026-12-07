"""
Importing a GPX track takes the contest's lock (the one a scheduling run's write and a calculator start take) for its writes, and
finds out when the flight was deleted meanwhile instead of reporting a saved track.
"""

import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

from display.models import Contestant, ContestantUploadedTrack
from display.tests import test_schedule_contestants_safety as base
from playback_tools import playback

GPX = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
    b'<trkpt lat="60.0" lon="11.0"><time>2026-12-20T10:00:00Z</time></trkpt>'
    b'<trkpt lat="60.001" lon="11.001"><time>2026-12-20T10:00:10Z</time></trkpt>'
    b"</trkseg></trk></gpx>"
)


class TestGpxImportLock(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.processor = self.enterContext(patch.object(playback, "ContestantProcessor"))
        self.enterContext(patch.object(playback, "RedisQueue"))
        self.enterContext(patch.object(playback, "cancel_termination_request"))

    def test_the_track_is_saved_under_the_contest_lock(self, *_args):
        flight = self.make_flight(self.teams[0], base.FIRST + base.minutes(10), 1)
        with CaptureQueriesContext(connection) as queries:
            playback.insert_gpx_file(flight, GPX)
        statements = [query["sql"] for query in queries]
        self.assertTrue(ContestantUploadedTrack.objects.filter(contestant=flight).exists())
        locked = [i for i, sql in enumerate(statements) if "FOR UPDATE" in sql.upper() and "FROM `display_contest` " in sql]
        inserted = [i for i, sql in enumerate(statements) if sql.upper().startswith("INSERT") and "uploadedtrack" in sql.lower()]
        self.assertTrue(locked and inserted, statements)
        self.assertLess(locked[0], inserted[0])

    def test_a_flight_deleted_before_the_track_is_saved_is_reported_and_nothing_is_saved(self, *_args):
        flight = self.make_flight(self.teams[0], base.FIRST + base.minutes(10), 1)
        pk = flight.pk
        Contestant.objects.filter(pk=pk).delete()
        with self.assertRaises(playback.GpxImportError) as caught:
            playback.insert_gpx_file(flight, GPX)
        self.assertIn("no longer exists", str(caught.exception))
        self.assertFalse(ContestantUploadedTrack.objects.filter(contestant_id=pk).exists())
        self.processor.assert_not_called()

    def test_a_flight_the_scheduler_moved_meanwhile_gets_its_finish_time_from_the_moved_take_off(self, *_args):
        flight = self.make_flight(self.teams[0], base.FIRST + base.minutes(10), 1)
        moved = base.FIRST + base.minutes(90)
        # The scheduler's write, after this copy of the flight was loaded
        Contestant.objects.filter(pk=flight.pk).update(takeoff_time=moved, finished_by_time=moved + base.minutes(60))
        # The clock is fixed before the moved take-off (the import never finishes a flight before "now")
        frozen = base.FIRST - datetime.timedelta(days=1)

        class FrozenDatetime(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return frozen

        clock = SimpleNamespace(**{name: getattr(datetime, name) for name in dir(datetime) if not name.startswith("__")})
        clock.datetime = FrozenDatetime
        with patch.object(playback, "datetime", clock):
            playback.insert_gpx_file(flight, GPX)
        self.assertEqual(moved + datetime.timedelta(seconds=1), Contestant.objects.get(pk=flight.pk).finished_by_time)
