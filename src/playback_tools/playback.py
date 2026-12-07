import datetime
import time
from urllib.parse import urlencode

import logging
import requests
import gpxpy

from display.calculators.contestant_processor import ContestantProcessor
from display.utilities.calculator_termination_utilities import cancel_termination_request
from display.utilities.coordinate_utilities import calculate_speed_between_points, calculate_bearing

from django.db import transaction
from django.db.models import F
from display.models import Contest, Contestant, ContestantUploadedTrack

import os

from display.utilities.tracking_definitions import TrackingService
from redis_queue import RedisQueue, RedisEmpty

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


def recalculate_live_contestant(contestant: "Contestant"):
    try:
        contestant.contestantuploadedtrack.delete()
        logger.debug("Deleted existing uploaded track")
    except:
        pass
    contestant.contestantreceivedposition_set.all().delete()
    now = datetime.datetime.now(datetime.timezone.utc)
    if contestant.finished_by_time > now:
        contestant.finished_by_time = max(contestant.takeoff_time + datetime.timedelta(seconds=1), now)
        contestant.save(update_fields=["finished_by_time"])
    if contestant.tracking_service == TrackingService.TRACCAR:
        track = contestant.get_traccar_track()
    elif contestant.tracking_service == TrackingService.FLY_MASTER:
        track = contestant.get_flymaster_track()
    if len(track):
        queue_name = f"override_{contestant.pk}"
        q = RedisQueue(queue_name)
        while not q.empty():
            try:
                q.pop()
            except RedisEmpty:
                break
        for i in track:
            q.append(i)
        q.append(None)
        logger.debug(f"Loaded {len(track)} positions")
        cancel_termination_request(contestant.pk)
        contestant_processor = ContestantProcessor(contestant, live_processing=False, queue_name_override=queue_name, recalculate=True)
        contestant_processor.run()
        while not q.empty():
            try:
                q.pop()
            except RedisEmpty:
                break
    else:
        logger.warning("Empty track for contestant, ignoring")
    Contestant.objects.filter(pk=contestant.pk).update(track_version=F("track_version") + 1)


def recalculate_from_existing_positions_sync(contestant: "Contestant"):
    positions = contestant.contestantreceivedposition_set.filter(interpolated=False).order_by("time")
    if positions.exists():
        queue_name = f"override_{contestant.pk}"
        q = RedisQueue(queue_name)
        while not q.empty():
            try:
                q.pop()
            except RedisEmpty:
                break
        
        for pos in positions:
            data = {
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
            q.append(data)
        q.append(None)
        
        logger.info(f"Loaded {positions.count()} existing positions for recalculation")
        cancel_termination_request(contestant.pk)
        
        # We must clear existing scores and interpolated positions before starting
        contestant.reset_track_and_score()
        # Wait, reset_track_and_score might delete the positions we just read if we are not careful.
        # But we already read them into memory (or at least the QuerySet was evaluated if we iterated).
        # Actually, let's be safe and evaluate the list.
        
        contestant_processor = ContestantProcessor(contestant, live_processing=False, queue_name_override=queue_name, recalculate=True)
        contestant_processor.run()
        
        while not q.empty():
            try:
                q.pop()
            except RedisEmpty:
                break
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


class GpxImportError(ValueError):
    """A GPX file that cannot be scored: it cannot be read, or has no position with a time. In words for the caller."""


def insert_gpx_file(contestant_object: "Contestant", file):
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        gpx = gpxpy.parse(file)
        logger.debug("Successfully parsed GPX file")
    except Exception as error:
        logger.exception("Failed parsing GPX file")
        raise GpxImportError("The GPX file could not be read") from error
    positions = []
    index = 0
    previous_point = None
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                if point.time:
                    try:
                        speed = 0.0
                        course = 0.0
                        if previous_point:
                            speed = calculate_speed_between_points(
                                (previous_point["latitude"], previous_point["longitude"]),
                                (float(point.latitude), float(point.longitude)),
                                previous_point["device_time"],
                                point.time,
                            )
                            # logger.debug(f"speed: {speed}")
                            course = calculate_bearing(
                                (previous_point["latitude"], previous_point["longitude"]),
                                (point.latitude, point.longitude),
                            )
                        point_dict = {
                            "deviceId": contestant_object.tracker_device_id,
                            "id": index,
                            "latitude": float(point.latitude),
                            "longitude": float(point.longitude),
                            "altitude": float(point.elevation) if point.elevation else 0,
                            "attributes": {"batteryLevel": 1.0, "course": course},
                            "speed": speed,
                            "course": course,
                            "device_time": point.time,
                        }
                        positions.append(point_dict)
                        previous_point = point_dict
                        index += 1
                    except Exception as e:
                        logger.warning(f"Skipping point {index} due to error: {e}")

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
    queue_name = f"override_{contestant_object.pk}"
    q = RedisQueue(queue_name)
    while not q.empty():
        try:
            q.pop()
        except RedisEmpty:
            break
    for i in positions:
        q.append(i)
    q.append(None)
    cancel_termination_request(contestant_object.pk)
    contestant_processor = ContestantProcessor(contestant_object, live_processing=False, queue_name_override=queue_name, recalculate=True)
    contestant_processor.run()
    while not q.empty():
        try:
            q.pop()
        except RedisEmpty:
            break
    Contestant.objects.filter(pk=contestant_object.pk).update(track_version=F("track_version") + 1)
