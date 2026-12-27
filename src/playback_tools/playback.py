import datetime
import time
import uuid
from urllib.parse import urlencode

import logging
import requests
import gpxpy
import math
from dataclasses import dataclass
from typing import Optional

from display.calculators.contestant_processor import ContestantProcessor
from display.utilities.calculator_termination_utilities import cancel_termination_request
from display.utilities.coordinate_utilities import (
    calculate_bearing,
    calculate_distance_lat_lon,
    calculate_speed_between_points,
)

from django.core.cache import caches
from django.db import transaction
from django.db.models import F
from display.models import Contest, Contestant, ContestantUploadedTrack

import os

from display.utilities.tracking_definitions import TrackingService
from redis_queue import RedisQueue

TRACCAR_HOST = os.environ.get("TRACCAR_HOST", "traccar")
server = f"{TRACCAR_HOST}:5055"

logger = logging.getLogger(__name__)


# server = 'localhost:5055'


def build_traccar_track(
    filename,
    today: datetime.datetime,
    start_index: int = 0,
    starting_time: datetime.datetime = None,
    leadtime_seconds: int = 0,
    time_offset: datetime.timedelta = datetime.timedelta(minutes=0),
):
    with open(filename, "r") as i:
        gpx = gpxpy.parse(i)
    positions = []
    lead = datetime.timedelta(seconds=leadtime_seconds)
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points[start_index:]:
                now = today.replace(
                    hour=point.time.hour,
                    minute=point.time.minute,
                    second=point.time.second,
                    microsecond=point.time.microsecond,
                )
                now += time_offset
                if starting_time is None or now > starting_time - lead:
                    positions.append((now.astimezone(), point.latitude, point.longitude))
    return positions


def load_data_traccar(tracks, offset=30, leadtime=0, round_sleep=0.2, contestant_map=None):
    def send(id, time, lat, lon, speed):
        params = (("id", id), ("timestamp", int(time)), ("lat", lat), ("lon", lon), ("speed", speed))
        requests.post("http://" + server + "/?" + urlencode(params))

    next_times = {}
    previous_positions = {}
    index = 0
    for contestant_name, (positions, start_time) in tracks.items():
        next_times[contestant_name] = start_time - datetime.timedelta(seconds=index * offset + leadtime)
        index += 1
    count = 0
    time_step = 2
    first_round = True
    while True:
        remaining = False
        for contestant_name, (positions, start_time) in tracks.items():
            next_times[contestant_name] += datetime.timedelta(seconds=time_step)
            while len(positions) > 0 and positions[0][0] < next_times[contestant_name]:
                count += 1
                stamp, latitude, longitude = positions.pop(0)
                try:
                    p_stamp, p_latitude, p_longitude = previous_positions[contestant_name]
                    speed = calculate_speed_between_points(
                        (p_latitude, p_longitude), (latitude, longitude), p_stamp, stamp
                    )
                except KeyError:
                    speed = 0
                previous_positions[contestant_name] = (stamp, latitude, longitude)
                if not first_round:
                    if contestant_map and contestant_name in contestant_map:
                        print(f"Saving contestant {contestant_map[contestant_name]}")
                        contestant_map[contestant_name].save()
                        del contestant_map[contestant_name]
                    send(contestant_name, time.mktime(stamp.timetuple()), latitude, longitude, speed)
            remaining = remaining or len(positions) > 0
        print(count)
        first_round = False
        time.sleep(round_sleep)
        if not remaining:
            break


# Long enough for any recalculation. The TTL only matters when the run's own cleanup never runs (the worker is killed):
# the positions are still in the database or Traccar, so the recalculation can be run again.
RECALCULATION_QUEUE_TTL_SECONDS = 24 * 3600


def recalculation_queue(contestant_pk: int) -> tuple[str, RedisQueue]:
    """
    A position queue of its own for one recalculation run (or GPX import) of a contestant, and its name for
    ContestantProcessor(queue_name_override=...). Its own, so that a run that fails and clears its queue never clears
    the queue of another run of the same contestant.
    """
    queue_name = f"override_{contestant_pk}_{uuid.uuid4().hex}"
    return queue_name, RedisQueue(queue_name, ttl_seconds=RECALCULATION_QUEUE_TTL_SECONDS)


def recalculate_live_contestant(contestant: "Contestant"):
    """
    "Recalculate live track": scores the flight again from its tracker's positions, loaded again from Traccar (or
    Flymaster). Nothing stored is deleted before the replacement positions are in hand:

    - a flight whose track was uploaded (a GPX file) is recalculated from the upload, which is kept; the tracker has
      none of its positions, so loading from it would leave the flight without a track;
    - when the tracker returns no positions for the flight's window, the flight is recalculated from what is stored
      (recalculate_from_existing_positions_sync);
    - otherwise the stored positions are replaced by the tracker's when the calculator starts (ContestantProcessor with
      recalculate=True resets the track), after the track has been fetched and queued.
    """
    if has_uploaded_track(contestant):
        logger.info(f"{contestant}: The track was uploaded, recalculating from the upload")
        recalculate_from_existing_positions_sync(contestant)
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    if contestant.finished_by_time > now:
        contestant.finished_by_time = max(contestant.takeoff_time + datetime.timedelta(seconds=1), now)
        contestant.save(update_fields=["finished_by_time"])
    track = []
    if contestant.tracking_service == TrackingService.TRACCAR:
        track = contestant.get_traccar_track()
    elif contestant.tracking_service == TrackingService.FLY_MASTER:
        track = contestant.get_flymaster_track()
    if not len(track):
        logger.warning(f"{contestant}: The tracker returned no positions, recalculating from the stored positions")
        recalculate_from_existing_positions_sync(contestant)
        return
    _recalculate_from_positions(contestant, track)
    # The tracker's positions are the flight's now: an input kept from an interrupted replay is out of date
    caches["durable"].delete(_staged_input_key(contestant.pk))
    Contestant.objects.filter(pk=contestant.pk).update(track_version=F("track_version") + 1)


def _recalculate_from_positions(contestant: "Contestant", track: list[dict]):
    """Scores the flight from these position reports, replacing its stored positions, track and score."""
    queue_name, q = recalculation_queue(contestant.pk)
    try:
        for i in track:
            q.append(i)
        q.append(None)
        logger.debug(f"Loaded {len(track)} positions")
        cancel_termination_request(contestant.pk)
        # Resets the track and score, deleting the stored positions: only now that the new ones are queued
        contestant_processor = ContestantProcessor(
            contestant, live_processing=False, queue_name_override=queue_name, recalculate=True
        )
        contestant_processor.run()
    finally:
        # Also when filling the queue or the run fails
        q.clear()


def has_uploaded_track(contestant: "Contestant") -> bool:
    """Whether the flight's track was uploaded (a GPX file) rather than received from its tracker."""
    # The reverse one-to-one raises RelatedObjectDoesNotExist, an AttributeError, when there is none
    return hasattr(contestant, "contestantuploadedtrack")


def _staged_input_key(contestant_pk: int) -> str:
    return f"recalculation_input_{contestant_pk}"


def move_staged_recalculation_input(from_contestant_pk: int, to_contestant_pk: int):
    """The flight was replaced by a new contestant ("Recalculate with new start time"): its staged input goes along."""
    durable = caches["durable"]
    staged = durable.get(_staged_input_key(from_contestant_pk))
    if staged is not None:
        durable.set(_staged_input_key(to_contestant_pk), staged, timeout=None)
        durable.delete(_staged_input_key(from_contestant_pk))


def _stored_positions(contestant: "Contestant") -> list[dict]:
    return [
        {
            "id": pos.position_id,
            "deviceId": pos.device_id,
            "attributes": {"course": pos.course, "batteryLevel": pos.battery_level},
            "device_time": pos.time,
            "latitude": pos.latitude,
            "longitude": pos.longitude,
            "altitude": pos.altitude,
            "speed": pos.speed,
            "time": pos.time.isoformat(),
            "server_time": pos.server_time,
        }
        for pos in contestant.contestantreceivedposition_set.filter(interpolated=False).order_by("time")
    ]


def recalculate_from_existing_positions_sync(contestant: "Contestant"):
    """
    Scores the flight again from what is stored for it, without loading anything from its tracker:

    - an uploaded track (a GPX file) is replayed from the upload, which is complete and is kept;
    - otherwise from the stored positions. The calculator deletes them when it starts and stores them again as it
      replays them, so a replay that is interrupted (a worker killed, a failure) would leave only part of them. They
      are therefore staged first, in the durable Redis cache without expiry, and the staged copy is removed only after
      the replay has finished; a later recalculation of the flight replays the staged copy instead of the part.
    """
    staged = False
    if has_uploaded_track(contestant):
        positions = list(contestant.contestantuploadedtrack.track)
    else:
        durable = caches["durable"]
        key = _staged_input_key(contestant.pk)
        positions = durable.get(key)
        if positions is not None:
            logger.info(f"{contestant}: Replaying the positions staged by an earlier recalculation that did not finish")
        else:
            positions = _stored_positions(contestant)
            if positions:
                durable.set(key, positions, timeout=None)
        staged = bool(positions)
    if positions:
        logger.info(f"{contestant}: Loaded {len(positions)} existing positions for recalculation")
        _recalculate_from_positions(contestant, positions)
        if staged:
            caches["durable"].delete(_staged_input_key(contestant.pk))
    else:
        logger.warning(f"No existing positions found for contestant {contestant}")
    Contestant.objects.filter(pk=contestant.pk).update(track_version=F("track_version") + 1)


class InvalidGpxTimeFormatException(Exception): ...


def validate_gpx_file(file):
    gpx = gpxpy.parse(file)
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                if point.time is None or point.time.tzinfo is None:
                    raise InvalidGpxTimeFormatException("Timezone information is missing")
    return gpx


class GpxImportError(ValueError):
    """A GPX file that cannot be scored: it cannot be read, or has no position with a time. In words for the caller."""


# A GPX file can hold a second stream of positions interleaved with the aircraft's own (seen on 2026-12-12: phone-recorded
# files with, every second, a point a few milliseconds after the real one but kilometres away, often with a negative
# altitude). Scored as one track, the aircraft jumps back and forth between the two, which wrecks the gate, corridor and
# backtracking scoring. So the points are split into streams, each point going to the longest stream it can be reached
# from at no more than GPX_MAXIMUM_PLAUSIBLE_SPEED_KNOTS (a jump of up to GPX_OUTLIER_MINIMUM_DISTANCE_METRES always counts
# as reachable: GPS noise between points close in time), and only the stream with the most points is imported.
GPX_MAXIMUM_PLAUSIBLE_SPEED_KNOTS = 400
GPX_OUTLIER_MINIMUM_DISTANCE_METRES = 300
# Streams compared with each point, the most recently extended first: bounds the work for a file full of noise
GPX_MAXIMUM_STREAMS_COMPARED = 20


def _is_reachable(previous: dict, point: dict) -> bool:
    distance = calculate_distance_lat_lon(
        (previous["latitude"], previous["longitude"]), (point["latitude"], point["longitude"])
    )
    if distance <= GPX_OUTLIER_MINIMUM_DISTANCE_METRES:
        return True
    seconds = max(abs((point["device_time"] - previous["device_time"]).total_seconds()), 1.0)
    return distance / 1852 / (seconds / 3600) <= GPX_MAXIMUM_PLAUSIBLE_SPEED_KNOTS


def _streams(points: list[dict]) -> list[list[dict]]:
    """The streams the points are split into (see GPX_MAXIMUM_PLAUSIBLE_SPEED_KNOTS), the most recently extended last."""
    streams: list[list[dict]] = []  # the most recently extended last
    longest: Optional[list[dict]] = None
    for point in points:
        compared = streams[-GPX_MAXIMUM_STREAMS_COMPARED:]
        # The longest stream is always compared too, so a burst of noise cannot push the aircraft's own stream out of the
        # window and split its track in two
        if longest is not None and not any(stream is longest for stream in compared):
            compared = [longest] + compared
        candidates = [stream for stream in compared if _is_reachable(stream[-1], point)]
        if candidates:
            stream = max(candidates, key=len)
            # By identity: list.remove() compares the streams' contents point by point
            del streams[next(i for i in range(len(streams) - 1, -1, -1) if streams[i] is stream)]
        else:
            stream = []
        stream.append(point)
        streams.append(stream)
        if longest is None or len(stream) > len(longest):
            longest = stream
    return streams


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number:,} {singular if number == 1 else plural}"


@dataclass(frozen=True)
class GpxPointsSummary:
    """How many of the points in a GPX file were imported, and why the others were left out."""

    total: int  # every track point in the file
    kept: int
    # No time (an upload through the API is refused for this, see validate_gpx_file)
    without_time: int = 0
    # Not numbers, or outside -90..90 / -180..180
    invalid_coordinates: int = 0
    # In a stream of two or more points beside the main one: a second track interleaved with the aircraft's
    second_track: int = 0
    # Alone in its stream: reachable from no other point without an impossible speed
    impossible_speed: int = 0

    @property
    def left_out(self) -> int:
        return self.without_time + self.invalid_coordinates + self.second_track + self.impossible_speed

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "kept": self.kept,
            "left_out": self.left_out,
            "second_track": self.second_track,
            "impossible_speed": self.impossible_speed,
            "invalid_coordinates": self.invalid_coordinates,
            "without_time": self.without_time,
        }

    def message(self) -> str:
        """For the organiser who uploaded the file, in plain words; empty when nothing was left out."""
        if not self.left_out:
            return ""
        reasons = []
        if self.second_track:
            reasons.append(f"{self.second_track:,} belonged to a second track interleaved with the aircraft's")
        if self.impossible_speed:
            speeds = "an impossible speed" if self.impossible_speed == 1 else "impossible speeds"
            reasons.append(f"{self.impossible_speed:,} implied {speeds}")
        if self.invalid_coordinates:
            reasons.append(f"{self.invalid_coordinates:,} had invalid coordinates")
        if self.without_time:
            reasons.append(f"{self.without_time:,} had no time")
        listed = reasons[0] if len(reasons) == 1 else ", ".join(reasons[:-1]) + " and " + reasons[-1]
        verb = "was" if self.left_out == 1 else "were"
        return (
            f"{self.left_out:,} of {_count(self.total, 'point', 'points')} in the uploaded file {verb} left out: {listed}. "
            "The import will leave these points out; check the file if this is unexpected."
        )


def gpx_points_to_positions(gpx, device_id: str) -> list[dict]:
    """
    The positions of the points with a time in a parsed GPX file, in file order, keeping only the main stream of points (see
    GPX_MAXIMUM_PLAUSIBLE_SPEED_KNOTS). Speed and course are derived from the previous position kept.
    """
    return gpx_points_to_positions_with_summary(gpx, device_id)[0]


def summarise_gpx_points(gpx) -> GpxPointsSummary:
    """What gpx_points_to_positions would keep of a parsed GPX file and leave out, without building the positions."""
    return _main_points_and_summary(gpx)[1]


def gpx_points_to_positions_with_summary(gpx, device_id: str) -> tuple[list[dict], GpxPointsSummary]:
    """gpx_points_to_positions, and what it left out."""
    main_points, summary = _main_points_and_summary(gpx)
    return _positions(main_points, device_id), summary


def _main_points_and_summary(gpx) -> tuple[list[dict], GpxPointsSummary]:
    total = 0
    without_time = 0
    invalid_coordinates = 0
    points = []
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                total += 1
                if not point.time:
                    without_time += 1
                    continue
                try:
                    latitude, longitude = float(point.latitude), float(point.longitude)
                    if not (math.isfinite(latitude) and math.isfinite(longitude)):
                        raise ValueError(f"coordinates {latitude}, {longitude} are not numbers")
                    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                        raise ValueError(f"coordinates {latitude}, {longitude} are out of range")
                    points.append(
                        {
                            "latitude": latitude,
                            "longitude": longitude,
                            "altitude": float(point.elevation) if point.elevation else 0,
                            "device_time": point.time,
                        }
                    )
                except Exception as e:
                    invalid_coordinates += 1
                    logger.warning(f"Skipping GPX point {len(points)} due to error: {e}")
    streams = _streams(points)
    main = max(streams, key=len) if streams else []  # the main stream: only it is imported
    left_out_streams = [stream for stream in streams if stream is not main]
    summary = GpxPointsSummary(
        total=total,
        kept=len(main),
        without_time=without_time,
        invalid_coordinates=invalid_coordinates,
        second_track=sum(len(stream) for stream in left_out_streams if len(stream) > 1),
        impossible_speed=sum(1 for stream in left_out_streams if len(stream) == 1),
    )
    return main, summary


def _positions(points: list[dict], device_id: str) -> list[dict]:
    positions = []
    previous_point = None
    for index, point in enumerate(points):
        speed = 0.0
        course = 0.0
        if previous_point:
            speed = calculate_speed_between_points(
                (previous_point["latitude"], previous_point["longitude"]),
                (point["latitude"], point["longitude"]),
                previous_point["device_time"],
                point["device_time"],
            )
            course = calculate_bearing(
                (previous_point["latitude"], previous_point["longitude"]),
                (point["latitude"], point["longitude"]),
            )
        position = {
            "deviceId": device_id,
            "id": index,
            "latitude": point["latitude"],
            "longitude": point["longitude"],
            "altitude": point["altitude"],
            "attributes": {"batteryLevel": 1.0, "course": course},
            "speed": speed,
            "course": course,
            "device_time": point["device_time"],
        }
        positions.append(position)
        previous_point = position
    return positions


def insert_gpx_file(contestant_object: "Contestant", file):
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        gpx = gpxpy.parse(file)
        logger.debug("Successfully parsed GPX file")
    except Exception as error:
        logger.exception("Failed parsing GPX file")
        raise GpxImportError("The GPX file could not be read") from error
    positions, summary = gpx_points_to_positions_with_summary(gpx, contestant_object.tracker_device_id)
    if summary.left_out:
        logger.info(f"{contestant_object}: Left out GPX points: {summary.as_dict()}")

    # if len(positions) > 0:
    #     first_time = positions[0]["device_time"]
    #     last_time = positions[-1]["device_time"]
    #     if last_time < now:
    #         # If the track is in the past, update all times to match it
    #         contestant_object.tracker_start_time = first_time - datetime.timedelta(minutes=30)
    #         contestant_object.takeoff_time = first_time
    #         contestant_object.finished_by_time = last_time + datetime.timedelta(minutes=30)
    #         contestant_object.save(update_fields=["tracker_start_time", "takeoff_time", "finished_by_time"])
    #     elif contestant_object.finished_by_time > now:
    #         contestant_object.finished_by_time = max(contestant_object.takeoff_time + datetime.timedelta(seconds=1), now)
    #         contestant_object.save(update_fields=["finished_by_time"])

    # The same contest lock as a scheduling run's write and a calculator start take: a run that is deleting this flight either
    # finishes first (and the flight is found missing here) or waits until the track is saved (and then sees a flight
    # that has flown). Held for the writes only, not for the parsing above or the processing below.
    with transaction.atomic():
        if not Contest.objects.select_for_update().filter(pk=contestant_object.navigation_task.contest_id).exists():
            raise GpxImportError("The contest no longer exists, so the track was not imported")
        try:
            # The timing as it is now (a scheduling run may have moved the flight while the file was being read): the finish
            # time below is derived from it
            contestant_object.refresh_from_db(fields=["takeoff_time", "tracker_start_time", "finished_by_time"])
        except Contestant.DoesNotExist:
            raise GpxImportError(
                "The flight no longer exists (it was deleted, for example by a scheduling run), so the track was not imported"
            ) from None
        if contestant_object.finished_by_time > now:
            contestant_object.finished_by_time = max(contestant_object.takeoff_time + datetime.timedelta(seconds=1), now)
            contestant_object.save(update_fields=["finished_by_time"])
        try:
            contestant_object.contestantuploadedtrack.delete()
            logger.debug("Deleted existing uploaded track")
        except:
            pass
        contestant_object.contestantreceivedposition_set.all().delete()
        ContestantUploadedTrack.objects.create(contestant=contestant_object, track=positions)
    logger.debug("Created new uploaded track with {} positions".format(len(positions)))
    if len(positions) == 0:
        logger.debug("No positions, returning")
        raise GpxImportError("The GPX file has no position with a time")
    queue_name, q = recalculation_queue(contestant_object.pk)
    try:
        for i in positions:
            q.append(i)
        q.append(None)
        cancel_termination_request(contestant_object.pk)
        contestant_processor = ContestantProcessor(
            contestant_object, live_processing=False, queue_name_override=queue_name, recalculate=True
        )
        contestant_processor.run()
    finally:
        # Also when filling the queue or the run fails
        q.clear()
    Contestant.objects.filter(pk=contestant_object.pk).update(track_version=F("track_version") + 1)
