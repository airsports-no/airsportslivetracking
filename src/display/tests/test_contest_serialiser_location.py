"""
A contest without a (readable) location has latitude/longitude 0.0 on the model; the API must say "no location" (null)
instead, or every map draws the contest as a marker in the sea at 0,0.
"""

from django.test import SimpleTestCase

from display.models import Contest
from display.serialisers import ContestSerialiser


class TestContestSerialiserLocation(SimpleTestCase):
    def coordinates(self, location):
        serialiser = ContestSerialiser()
        contest = Contest(name="x", location=location)
        return serialiser.get_latitude(contest), serialiser.get_longitude(contest)

    def test_a_location_is_given(self):
        self.assertEqual(self.coordinates("60.8,11.1"), (60.8, 11.1))

    def test_a_location_on_the_equator_or_meridian_is_still_a_location(self):
        self.assertEqual(self.coordinates("0.0,11.1"), (0.0, 11.1))

    def test_no_location_is_null(self):
        for location in ("", None, "garbage", "0,0"):
            self.assertEqual(self.coordinates(location), (None, None), location)
