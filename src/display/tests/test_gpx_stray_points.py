"""
A GPX file with a second stream of points interleaved with the aircraft's own (contest 1025 on 2026-12-12: every second a point
a few milliseconds after the real one, kilometres away, with a negative altitude) is imported as the aircraft's track only.
"""

import datetime

import gpxpy
from django.test import SimpleTestCase

from playback_tools.playback import GpxPointsSummary, gpx_points_to_positions, summarise_gpx_points

START = datetime.datetime(2026, 12, 12, 10, 55, 0, 153000, tzinfo=datetime.timezone.utc)
# About 80 knots northwards
STEP_DEGREES = 0.00037


def gpx_file(points: list[tuple[datetime.datetime, float, float, float]]) -> str:
    rows = "".join(
        f'<trkpt lat="{latitude}" lon="{longitude}"><ele>{altitude}</ele><time>{time.isoformat()}</time></trkpt>'
        for time, latitude, longitude, altitude in points
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">'
        f"<trk><trkseg>{rows}</trkseg></trk></gpx>"
    )


def aircraft(second: int) -> tuple[datetime.datetime, float, float, float]:
    return START + datetime.timedelta(seconds=second), 41.5 + second * STEP_DEGREES, 1.7, 700.0


def stray(second: int) -> tuple[datetime.datetime, float, float, float]:
    # 10 km south east, 4 ms after the aircraft's point of the same second
    return START + datetime.timedelta(seconds=second, milliseconds=4), 41.43 + second * 0.0001, 1.77, -20.0 - second


def imported(points) -> list[dict]:
    return gpx_points_to_positions(gpxpy.parse(gpx_file(points)), "")


class GpxStrayPointsTest(SimpleTestCase):
    def assert_only_aircraft(self, positions: list[dict], seconds: range):
        self.assertEqual([aircraft(second)[0] for second in seconds], [p["device_time"] for p in positions])
        self.assertTrue(all(p["altitude"] == 700.0 for p in positions))
        # Speed and course come from the previous aircraft point, not from a stray one
        self.assertTrue(all(70 < p["speed"] < 90 for p in positions[1:]), [p["speed"] for p in positions])
        self.assertTrue(all(p["course"] < 1 or p["course"] > 359 for p in positions[1:]))

    def test_interleaved_stray_points_are_left_out(self):
        points = []
        for second in range(60):
            points.append(aircraft(second))
            if 20 <= second < 40:
                points.append(stray(second))
        self.assert_only_aircraft(imported(points), range(60))

    def test_a_file_that_starts_with_a_stray_point_keeps_the_aircraft(self):
        points = [stray(0)]
        for second in range(1, 60):
            points.append(aircraft(second))
            if second % 2:
                points.append(stray(second))
        self.assert_only_aircraft(imported(points), range(1, 60))

    def test_a_long_gap_is_not_a_stray(self):
        # Ten minutes without a fix, 13 NM further on: reachable at about 80 knots
        points = [aircraft(second) for second in range(30)] + [aircraft(second) for second in range(630, 660)]
        self.assertEqual(60, len(imported(points)))

    def test_gps_noise_close_in_time_is_kept(self):
        points = [aircraft(second) for second in range(10)]
        time, latitude, longitude, altitude = aircraft(10)
        points.append((time - datetime.timedelta(milliseconds=990), latitude, longitude + 0.002, altitude))
        self.assertEqual(11, len(imported(points)))


class GpxNoiseBurstAndInvalidPointsTest(SimpleTestCase):
    def test_a_burst_of_noise_does_not_split_the_aircraft_track(self):
        noise = [(START + datetime.timedelta(seconds=100 + i), float(i % 2), float(i + 1), 0.0) for i in range(25)]
        points = [aircraft(s) for s in range(100)] + noise + [aircraft(s) for s in range(125, 225)]
        positions = imported(points)
        self.assertEqual(200, len(positions))
        self.assertTrue(all(p["altitude"] == 700.0 for p in positions))

    def test_a_point_with_impossible_coordinates_is_skipped_not_fatal(self):
        points = [aircraft(0), (START + datetime.timedelta(seconds=1), 91.0, 1.7, 700.0), aircraft(2)]
        positions = imported(points)
        self.assertEqual(2, len(positions))
        self.assertTrue(all(p["latitude"] < 90 for p in positions))


def summary(points) -> GpxPointsSummary:
    return summarise_gpx_points(gpxpy.parse(gpx_file(points)))


class GpxPointsSummaryTest(SimpleTestCase):
    def test_nothing_left_out(self):
        result = summary([aircraft(second) for second in range(30)])
        self.assertEqual(GpxPointsSummary(total=30, kept=30), result)
        self.assertEqual(0, result.left_out)
        self.assertEqual("", result.message())

    def test_interleaved_stray_points_count_as_a_second_track(self):
        points = []
        for second in range(60):
            points.append(aircraft(second))
            if 20 <= second < 40:
                points.append(stray(second))
        result = summary(points)
        self.assertEqual(GpxPointsSummary(total=80, kept=60, second_track=20), result)
        self.assertEqual(
            "20 of 80 points in the uploaded file were left out: 20 belonged to a second track interleaved with the "
            "aircraft's. The import will leave these points out; check the file if this is unexpected.",
            result.message(),
        )

    def test_a_burst_of_noise_counts_as_impossible_speeds_and_bad_coordinates_are_counted(self):
        noise = [(START + datetime.timedelta(seconds=100 + i), float(i % 2), float(i + 1), 0.0) for i in range(25)]
        points = (
            [aircraft(s) for s in range(100)]
            + noise
            + [aircraft(s) for s in range(125, 225)]
            + [(START + datetime.timedelta(seconds=300), 91.0, 1.7, 700.0)]
        )
        result = summary(points)
        self.assertEqual(GpxPointsSummary(total=226, kept=200, impossible_speed=25, invalid_coordinates=1), result)
        self.assertEqual(
            "26 of 226 points in the uploaded file were left out: 25 implied impossible speeds and 1 had invalid "
            "coordinates. The import will leave these points out; check the file if this is unexpected.",
            result.message(),
        )

    def test_the_summary_matches_the_positions_imported(self):
        points = [stray(0)]
        for second in range(1, 60):
            points.append(aircraft(second))
            if second % 2:
                points.append(stray(second))
        result = summary(points)
        self.assertEqual(len(imported(points)), result.kept)
        self.assertEqual(result.total, result.kept + result.left_out)

    def test_large_numbers_are_grouped_and_a_single_point_is_singular(self):
        message = GpxPointsSummary(total=4567, kept=4566, impossible_speed=1).message()
        self.assertTrue(
            message.startswith("1 of 4,567 points in the uploaded file was left out: 1 implied an impossible speed.")
        )
