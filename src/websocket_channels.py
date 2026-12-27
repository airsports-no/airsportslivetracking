import asyncio
import concurrent.futures
import contextlib
import contextvars
import functools
import datetime
import json
import logging
import os
import threading
import time
from typing import List, Optional, Dict, Any, TYPE_CHECKING

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from redis.exceptions import ReadOnlyError, RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

if TYPE_CHECKING:
    from display.models import (
        Contestant,
        ContestantReceivedPosition,
        ScoreLogEntry,
        TrackAnnotation,
        GateCumulativeScore,
        ContestantTrack,
        Contest,
    )

ANOMALY = "anomaly"
# Annotations carry the type of their gate too (see display.utilities.gate_definitions SECRETPOINT, UNKNOWN_LEG).
HIDDEN_GATE_TYPES = {"secret", "ul"}

logger = logging.getLogger(__name__)


class DateTimeEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (datetime.date, datetime.datetime)):
            return obj.isoformat()
        else:
            return super().default(obj)


def serialize_score_log_entry(entry: "ScoreLogEntry") -> dict:
    return {
        "id": entry.id,
        "time": entry.time,
        "contestant": entry.contestant_id,
        "gate": entry.gate,
        "message": entry.message,
        "string": entry.string,
        "points": entry.points,
        "planned": entry.planned,
        "actual": entry.actual,
        "offset_string": entry.offset_string,
        "times_string": entry.times_string,
        "type": entry.type,
        "score_type": entry.score_type,
        "score_kind": entry.score_kind,
    }


def serialize_track_annotation(annotation: "TrackAnnotation") -> dict:
    return {
        "id": annotation.id,
        "time": annotation.time,
        "contestant": annotation.contestant_id,
        "gate": annotation.gate,
        "type": annotation.type,
        "message": annotation.message,
        "latitude": annotation.latitude,
        "longitude": annotation.longitude,
        "gate_type": annotation.gate_type,
        "score_log_entry": annotation.score_log_entry_id,
    }


def serialize_photo_observation(observation) -> dict:
    return {
        "id": observation.id,
        "contestant": observation.contestant_id,
        "photo": observation.photo_id,
        "photo_name": observation.photo_name,
        "time": observation.time,
        "latitude": observation.latitude,
        "longitude": observation.longitude,
        "scored": observation.scored,
        "status": observation.status,
        "error_m": observation.error_m,
        "error_mm": observation.error_mm,
        "score_fraction": observation.score_fraction,
        "points": observation.points,
        "projected_latitude": observation.projected_latitude,
        "projected_longitude": observation.projected_longitude,
        "photo_projected_latitude": observation.photo_projected_latitude,
        "photo_projected_longitude": observation.photo_projected_longitude,
    }


def serialize_gate_cumulative_score(gs: "GateCumulativeScore") -> dict:
    return {
        "id": gs.id,
        "gate": gs.gate,
        "contestant": gs.contestant_id,
        "points": gs.points,
    }


def serialize_contestant_track(ct: "ContestantTrack") -> dict:
    from display.services.task_scoring import quality_track_fields

    return {
        **quality_track_fields(ct),
        "id": ct.id,
        "contestant": ct.contestant_id,
        "score": ct.score,
        "current_state": ct.current_state,
        "current_leg": ct.current_leg,
        "last_gate": ct.last_gate,
        "last_gate_time_offset": ct.last_gate_time_offset,
        "passed_starting_gate": ct.passed_starting_gate,
        "passed_finish_gate": ct.passed_finish_gate,
        "calculator_finished": ct.calculator_finished,
        "calculator_started": ct.calculator_started,
    }


def serialize_position(p: "ContestantReceivedPosition") -> dict:
    return {
        "latitude": p.latitude,
        "longitude": p.longitude,
        "altitude": p.altitude,
        "time": p.time,
        "progress": p.progress,
        "device_id": p.device_id,
        "course": p.course,
        "position_id": p.position_id,
        "interpolated": p.interpolated,
    }


def serialize_playing_card(pc: "PlayingCard") -> dict:
    return {
        "id": pc.id,
        "contestant": pc.contestant_id,
        "gate": pc.waypoint_name,
        "card": pc.card,
        "rank": pc.rank,
        "suit": pc.suit,
        "card_value": pc.rank,
        "card_suit": pc.suit,
        "card_string": pc.card,
        # When it was dealt (None for old cards): the map's replay shows the hand as it was at the replay's time
        "time": pc.time,
    }


def serialize_person(p: "Person") -> dict:
    return {
        "id": p.id,
        "first_name": p.first_name,
        "last_name": p.last_name,
    }


def serialize_crew(c: "Crew") -> dict:
    return {
        "id": c.id,
        "member1": serialize_person(c.member1),
        "member2": serialize_person(c.member2) if c.member2 else None,
    }


def serialize_aeroplane(a: "Aeroplane") -> dict:
    return {
        "id": a.id,
        "registration": a.registration,
        "colour": a.colour,
        "type": a.type,
        "picture": a.picture.url if a.picture else None,
    }


def serialize_club(c: "Club") -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "country": str(c.country),
        "country_flag_url": c.country_flag_url,
        "logo": c.logo.url if c.logo else None,
    }


def serialize_team(t: "Team") -> dict:
    return {
        "id": t.id,
        "name": str(t),
        "aeroplane": serialize_aeroplane(t.aeroplane),
        "crew": serialize_crew(t.crew),
        "club": serialize_club(t.club) if t.club else None,
        "country": str(t.country),
        "country_flag_url": t.country_flag_url,
        "logo": t.logo.url if t.logo else None,
    }


def serialize_contestant(c: "Contestant") -> dict:
    """
    The contestant as the live map's websocket group gets it, everybody alike: no tracker device id, and no times of
    the gates the task keeps hidden (see hidden_gate_names).
    """
    return {
        "id": c.id,
        "contest_id": c.navigation_task.contest_id,
        "name": str(c),
        "contestant_number": c.contestant_number,
        "team": serialize_team(c.team),
        "track_version": c.track_version,
        "score_version": c.score_version,
        "live_processing": getattr(c, "live_processing", True),
        "takeoff_time": c.takeoff_time,
        "finished_by_time": c.finished_by_time,
        "adaptive_start": c.adaptive_start,
        "gate_times": _without_hidden_gates(c.gate_times, c),
        "has_crossed_starting_line": c.has_crossed_starting_line,
        "is_test_flight": c.is_test_flight,
    }


# hidden_gate_names() is called for (nearly) every websocket message a live calculator sends, i.e. several times per
# position. For a contestant whose compiled route is in the legacy names-only format (every legacy task type, e.g. Air
# Sports Challenge) effective_waypoints_for() rebuilds the whole effective route each time: 40 ms for a 162-point
# route, which alone held a calculator below real-time speed (contest 1025, 2026-12-12). The names only change with
# the contestant's task configuration, so they are kept per configuration version, and for at most
# HIDDEN_GATE_NAMES_TTL_SECONDS to bound staleness for changes that do not touch the configuration (a route edit).
HIDDEN_GATE_NAMES_TTL_SECONDS = 30
_HIDDEN_GATE_NAMES_CACHE_SIZE = 256
_hidden_gate_names_cache: Dict[tuple, tuple] = {}


def hidden_gate_names(contestant: "Contestant") -> set:
    """
    The names of the secret and unknown-leg gates, for a task that keeps them hidden (display_secrets off): nothing
    about them may leave the server, as the map's own filtering is only advisory. Empty when the task shows secrets.
    Read only: callers must not change the returned set.
    """
    if contestant.navigation_task.display_secrets:
        return set()
    from display.services.gate_results import HIDDEN_GATES, effective_waypoints_for

    config = getattr(contestant, "contestanttaskconfiguration", None)
    key = (
        contestant.pk,
        contestant.navigation_task.route_id,
        getattr(config, "pk", None),
        getattr(config, "updated_at", None),
        getattr(config, "is_valid", None),
    )
    now = time.monotonic()
    cached = _hidden_gate_names_cache.get(key)
    if cached is not None and cached[0] > now:
        return cached[1]
    names = {w.name for w in effective_waypoints_for(contestant) if w.type in HIDDEN_GATES}
    if len(_hidden_gate_names_cache) >= _HIDDEN_GATE_NAMES_CACHE_SIZE:
        _hidden_gate_names_cache.clear()
    _hidden_gate_names_cache[key] = (now + HIDDEN_GATE_NAMES_TTL_SECONDS, names)
    return names


def _without_hidden_gates(gate_times: Optional[dict], contestant: "Contestant") -> Optional[dict]:
    hidden = hidden_gate_names(contestant)
    if not hidden or not isinstance(gate_times, dict):
        return gate_times
    return {gate: value for gate, value in gate_times.items() if gate not in hidden}


def generate_contestant_data_block(
    contestant: "Contestant",
    positions: List = None,
    annotations: List = None,
    log_entries: List = None,
    latest_time: datetime.datetime = None,
    gate_scores: List = None,
    playing_cards: List = None,
    contestant_track_data: dict = None,
    gate_times: Dict = None,
    gate_distance_and_estimate: Dict = None,
    danger_level: Dict = None,
):
    data = {
        "contestant_id": contestant.id,
        "msg_id": time.time_ns(),
        "score_version": contestant.score_version,
        "track_version": contestant.track_version,
    }
    data["positions"] = positions or []
    if annotations is not None:
        data["annotations"] = annotations
    if log_entries is not None:
        data["score_log_entries"] = log_entries
    if gate_scores is not None:
        data["gate_scores"] = gate_scores
    if playing_cards is not None:
        data["playing_cards"] = playing_cards
    if gate_times is not None:
        data["gate_times"] = gate_times
    elif contestant.adaptive_start:
        data["gate_times"] = contestant.gate_times
    if gate_distance_and_estimate is not None:
        data["gate_distance_and_estimate"] = gate_distance_and_estimate
    if danger_level is not None:
        data["danger_level"] = danger_level
    if contestant_track_data is not None:
        from display.services.hidden_route_data import public_track_fields

        data["contestant_track"] = public_track_fields(contestant_track_data, contestant.navigation_task)
    if latest_time:
        data["progress"] = contestant.calculate_progress(latest_time)
    if not contestant.navigation_task.display_secrets and ("annotations" in data or "score_log_entries" in data):
        from display.services.hidden_route_data import public_observation_log_items

        # No photo observation errors, nor the misses placed on the photos (display.services.hidden_route_data)
        for key in ("annotations", "score_log_entries"):
            if key in data:
                data[key] = public_observation_log_items(data[key], contestant.navigation_task)
    hidden = hidden_gate_names(contestant)
    if hidden:
        for key in ("annotations", "score_log_entries", "gate_scores"):
            if key in data:
                data[key] = [
                    item
                    for item in data[key]
                    if item.get("gate") not in hidden and item.get("gate_type") not in HIDDEN_GATE_TYPES
                ]
        for key in ("gate_times", "gate_distance_and_estimate"):
            if isinstance(data.get(key), dict):
                data[key] = {gate: value for gate, value in data[key].items() if gate not in hidden}
        if "playing_cards" in data:
            from display.services.hidden_route_data import public_playing_cards

            # The cards stay (the hand is public), without the gate and the time of those dealt at hidden gates
            data["playing_cards"] = public_playing_cards(data["playing_cards"], hidden)
    return data


# async_to_sync() called from a plain thread (a live calculator) runs every send in a brand-new event loop, and
# channels_redis keeps its connection pools per event loop: each group_send opened a new Redis connection (connect,
# AUTH, HELLO, CLIENT SETINFO), ran, and closed it again - 5 ms locally, 12 ms in production, several times per
# position. A process that sends continuously opts in to one long-lived event loop thread instead, so the channel
# layer's connections are reused (0.5 ms a send locally). Per process: a forked child (celery prefork) starts its own.
_persistent_loop: Optional[asyncio.AbstractEventLoop] = None
_persistent_loop_pid: Optional[int] = None
_persistent_loop_lock = threading.Lock()
_persistent_loop_enabled = False
PERSISTENT_LOOP_SEND_TIMEOUT_SECONDS = 30


def use_persistent_event_loop():
    """
    Send this process's websocket messages through one long-lived event loop (see above). Not under the unit tests:
    there the in-memory channel layer is read from the tests' own event loops.
    """
    global _persistent_loop_enabled
    from django.conf import settings

    if not getattr(settings, "IS_UNIT_TESTING", False):
        _persistent_loop_enabled = True


def _get_persistent_loop() -> asyncio.AbstractEventLoop:
    global _persistent_loop, _persistent_loop_pid
    with _persistent_loop_lock:
        if _persistent_loop is None or _persistent_loop_pid != os.getpid() or _persistent_loop.is_closed():
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, name="websocket-sender", daemon=True).start()
            _persistent_loop, _persistent_loop_pid = loop, os.getpid()
        return _persistent_loop


# Extra wait beyond the send's own deadline before the caller gives up on a loop that does not respond at all.
PERSISTENT_LOOP_STALL_GRACE_SECONDS = 10


async def _group_send_with_deadline(channel_layer, group_key: str, data: dict, timeout: float):
    # wait_for cancels the send at the deadline and only returns once the cancellation has completed, so a timed-out
    # send never finishes after a later one (the live map drops a message older than the last it showed, by msg_id).
    try:
        return await asyncio.wait_for(channel_layer.group_send(group_key, data), timeout)
    except asyncio.TimeoutError as error:
        # A RedisError: WebsocketFacade keeps the message and sends it again before the next one.
        raise RedisTimeoutError(f"group_send to {group_key} timed out after {timeout} s") from error


def _group_send(channel_layer, group_key: str, data: dict):
    if _persistent_loop_enabled:
        loop = _get_persistent_loop()
        future = asyncio.run_coroutine_threadsafe(
            _group_send_with_deadline(channel_layer, group_key, data, PERSISTENT_LOOP_SEND_TIMEOUT_SECONDS), loop
        )
        try:
            return future.result(timeout=PERSISTENT_LOOP_SEND_TIMEOUT_SECONDS + PERSISTENT_LOOP_STALL_GRACE_SECONDS)
        except concurrent.futures.TimeoutError as error:
            # The loop itself is not running the send (blocked). The cancellation is queued on the loop ahead of
            # any later send, which the loop runs in submission order, so ordering still holds.
            future.cancel()
            raise RedisTimeoutError(f"group_send to {group_key}: websocket sender loop not responding") from error
    return async_to_sync(channel_layer.group_send)(group_key, data)


# A calculator coalesces its contestant's full-state messages (display/calculators/full_state_send_coalescer.py). While
# one is registered for a contestant in this process, a call that would send that contestant's score log, annotations
# or basic information (after every score log entry, track update, ...) only tells it that the state changed; it sends
# the complete current state at most once per interval and when the calculator ends.
_full_state_coalescers: Dict[int, Any] = {}


def coalesce_full_state_sends(contestant_pk: int, coalescer) -> None:
    _full_state_coalescers[contestant_pk] = coalescer


def stop_coalescing_full_state_sends(contestant_pk: int, coalescer) -> None:
    if _full_state_coalescers.get(contestant_pk) is coalescer:
        del _full_state_coalescers[contestant_pk]


def _handed_to_coalescer(contestant: "Contestant", kind: str) -> bool:
    coalescer = _full_state_coalescers.get(getattr(contestant, "pk", None))
    if coalescer is None:
        return False
    coalescer.request(kind)
    return True


class _DeferredSends:
    def __init__(self):
        # (method name, contestant pk, args, kwargs): the contestant messages to build and send after the commit
        self.calls: list = []
        # Ready messages of other kinds, sent as they were
        self.messages: list = []


# While sends_deferred_until_commit() is active, the contestant messages and _safe_group_send are collected here.
_deferred_sends: contextvars.ContextVar[Optional[_DeferredSends]] = contextvars.ContextVar(
    "deferred_websocket_sends", default=None
)


def _built_after_commit_when_deferred(method):
    """
    Inside sends_deferred_until_commit() a contestant message is not built at all, only noted (once per contestant
    and kind): it is built after the commit from the contestant as the database then has it, so it carries the final
    state and versions rather than a snapshot from part way through the transaction.
    """

    @functools.wraps(method)
    def wrapper(self, contestant, *args, **kwargs):
        deferred = _deferred_sends.get()
        if deferred is None:
            return method(self, contestant, *args, **kwargs)
        call = (method.__name__, contestant.pk, args, tuple(sorted(kwargs.items())))
        if call not in deferred.calls:
            deferred.calls.append(call)

    return wrapper


@contextlib.contextmanager
def sends_deferred_until_commit():
    """
    Holds back the websocket messages sent inside the block until its database transaction commits, and drops them
    when the block raises: a browser must not be told about a change that is rolled back. Contestant messages are
    built after the commit (see _built_after_commit_when_deferred); any other message goes out as it was built.
    Outside a transaction they go out when the block ends. Nested blocks send with the outermost one.
    """
    from django.db import transaction

    if _deferred_sends.get() is not None:
        yield
        return
    deferred = _DeferredSends()
    token = _deferred_sends.set(deferred)
    try:
        yield
    finally:
        _deferred_sends.reset(token)

    def send():
        # Best effort: this runs after the commit, inside the caller's code (a GPX import, a calculator restart, ...),
        # and a failed publication must not stop what the caller does next.
        try:
            from display.models import Contestant

            facade = WebsocketFacade()
            for group_key, data in deferred.messages:
                facade._safe_group_send(group_key, data)
            contestants = Contestant.objects.in_bulk({pk for _, pk, _, _ in deferred.calls})
            for name, pk, args, kwargs in deferred.calls:
                if pk in contestants:
                    try:
                        getattr(facade, name)(contestants[pk], *args, **dict(kwargs))
                    except Exception:
                        logger.exception(f"Failed sending {name} for contestant {pk} after the commit")
        except Exception:
            logger.exception("Failed publishing the websocket messages held back until the commit")

    if deferred.calls or deferred.messages:
        transaction.on_commit(send)


class WebsocketFacade:
    def __init__(self):
        self.channel_layer = get_channel_layer()
        self._buffer = []
        self._max_buffer_size = 1000
        # Called before each message sent again from the buffer (a calculator renews its heartbeat: one call can send
        # many buffered messages, each up to the channel layer's timeout).
        self.before_buffered_send = None

    def _before_buffered_send(self):
        if self.before_buffered_send is not None:
            try:
                self.before_buffered_send()
            except Exception:
                logger.exception("before_buffered_send failed")

    def _flush_buffer(self):
        """
        Attempt to send all buffered messages.
        """
        if not self._buffer:
            return

        logger.info(f"Attempting to flush {len(self._buffer)} buffered websocket messages...")
        still_buffered = []
        
        # We process the buffer. If Redis is still down/read-only, we'll stop after the first failure 
        # to avoid repeated timeouts during this flush attempt.
        redis_available = True
        
        for group_key, data in self._buffer:
            if redis_available:
                self._before_buffered_send()
                try:
                    _group_send(self.channel_layer, group_key, data)
                except (RedisError, ReadOnlyError):
                    redis_available = False
                    still_buffered.append((group_key, data))
                except Exception as e:
                    logger.error(f"Unexpected error during buffer flush for {group_key}: {e}")
            else:
                still_buffered.append((group_key, data))
        
        self._buffer = still_buffered
        if not self._buffer:
            logger.info("Websocket buffer successfully flushed.")

    def _safe_group_send(self, group_key: str, data: dict):
        """
        Helper to send to a channel group while catching transient Redis errors (like ReadOnlyError during restarts).
        If sending fails, the message is buffered for later retry.
        """
        deferred = _deferred_sends.get()
        if deferred is not None:
            deferred.messages.append((group_key, data))
            return
        # Always try to flush existing buffer before sending new data
        buffered = bool(self._buffer)
        self._flush_buffer()
        if buffered:
            self._before_buffered_send()

        try:
            _group_send(self.channel_layer, group_key, data)
        except (RedisError, ReadOnlyError) as e:
            if len(self._buffer) < self._max_buffer_size:
                self._buffer.append((group_key, data))
                logger.warning(f"Failed to send to websocket group {group_key} due to Redis error: {e}. Message buffered (size: {len(self._buffer)}).")
            else:
                logger.error(f"Redis error and buffer full. Dropping message for {group_key}. Error: {e}")
        except Exception as e:
            logger.error(f"Unexpected error in _safe_group_send for {group_key}: {e}")

    @_built_after_commit_when_deferred
    def transmit_annotations(self, contestant: "Contestant", immediate: bool = False):
        if not immediate and _handed_to_coalescer(contestant, "annotations"):
            return
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        annotation_data = [serialize_track_annotation(a) for a in contestant.trackannotation_set.all()]
        channel_data = generate_contestant_data_block(contestant, annotations=annotation_data)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "annotations", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_photo_observations(self, contestant: "Contestant"):
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        from display.services.hidden_route_data import public_photo_observations

        # The public group: without the answer while the task hides secrets (display.services.hidden_route_data)
        observations = public_photo_observations(
            [serialize_photo_observation(o) for o in contestant.photo_observations.all()], contestant.navigation_task
        )
        channel_data = generate_contestant_data_block(contestant)
        channel_data["photo_observations"] = observations
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "photo_observations", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_score_log_entry(self, contestant: "Contestant", immediate: bool = False):
        if not immediate and _handed_to_coalescer(contestant, "score_log"):
            return
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        from display.services.gate_results import gate_results_for

        from display.models import ScoreLogEntry

        log_entries = [serialize_score_log_entry(e) for e in ScoreLogEntry.shown_on_map(contestant)]
        channel_data = generate_contestant_data_block(contestant, log_entries=log_entries)
        # Every new entry (a crossing without a time check too) brings the gates' results up to date on the map. They
        # are only an addition: if they cannot be built, the log entries still go out, and the score update that
        # sent them goes on.
        try:
            channel_data["gate_results"] = gate_results_for(contestant)
        except Exception:
            logger.exception("Could not build the gate results for contestant %s", contestant.pk)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "score_log", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_gate_score_entry(self, contestant: "Contestant"):
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        gate_scores = [serialize_gate_cumulative_score(gs) for gs in contestant.gatecumulativescore_set.all()]
        channel_data = generate_contestant_data_block(contestant, gate_scores=gate_scores)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "gate_score", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_playing_cards(self, contestant: "Contestant"):
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        playing_cards = [serialize_playing_card(pc) for pc in contestant.playingcard_set.all()]
        channel_data = generate_contestant_data_block(contestant, playing_cards=playing_cards)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "playing_cards", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_basic_information(self, contestant: "Contestant", immediate: bool = False):
        from display.models import ContestantTrack

        if not immediate and _handed_to_coalescer(contestant, "basic_information"):
            return

        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        # The track as the database has it, not the instance this contestant happens to hold: the calculators keep
        # several copies of it, each saving only the fields it changed (update_fields), so a copy that has not heard
        # of the start line being crossed would push the contestant back to "not started" for the browser.
        track = ContestantTrack.objects.filter(contestant_id=contestant.pk).first() or contestant.contestanttrack
        channel_data = generate_contestant_data_block(contestant, contestant_track_data=serialize_contestant_track(track))
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "basic_information", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    @_built_after_commit_when_deferred
    def transmit_contestant(self, contestant: "Contestant"):
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        channel_data = serialize_contestant(contestant)
        channel_data["msg_id"] = time.time_ns()
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "contestant", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    def transmit_delete_contestant(self, contestant: "Contestant"):
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        channel_data = {"contestant_id": contestant.pk, "msg_id": time.time_ns()}
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "contestant_delete", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    def transmit_navigation_task_position_data(
        self, contestant: "Contestant", positions: List["ContestantReceivedPosition"]
    ):
        if len(positions) == 0:
            return
        position_data = [serialize_position(p) for p in positions]
        channel_data = generate_contestant_data_block(
            contestant,
            positions=position_data,
            latest_time=positions[-1].time,
        )
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "position_data", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    def transmit_seconds_to_crossing_time_and_crossing_estimate(
        self,
        contestant: "Contestant",
        waypoint_name: str,
        seconds_to_planned_crossing: float,
        crossing_offset_estimate: float,
        score: float,
        final: bool,
        missed: bool,
        expected_time: datetime.datetime,
        position_time: datetime.datetime,
    ):
        if waypoint_name in hidden_gate_names(contestant):
            return
        # expected_time (the gate's required time) and position_time (the time of the position the estimate is made
        # from) let the live map tick its countdown locally between messages: see GateScoreArrowV2.
        channel_data = generate_contestant_data_block(
            contestant,
            gate_distance_and_estimate={
                "seconds_to_planned_crossing": seconds_to_planned_crossing,
                "estimated_crossing_offset": crossing_offset_estimate,
                "estimated_score": score,
                "final": final,
                "missed": missed,
                "waypoint_name": waypoint_name,
                "expected_time": expected_time,
                "position_time": position_time,
            },
        )
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "crossing_time", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    def transmit_danger_estimate_and_accumulated_penalty(
        self, contestant: "Contestant", danger_level: float, accumulated_score: float
    ):
        channel_data = generate_contestant_data_block(
            contestant,
            danger_level={"danger_level": danger_level, "accumulated_score": accumulated_score},
        )
        group_key = "tracking_{}".format(contestant.navigation_task.pk)
        self._safe_group_send(
            group_key,
            {
                "type": "tracking.data",
                "data": {"type": "danger_level", "data": json.dumps(channel_data, cls=DateTimeEncoder)},
            },
        )

    def transmit_airsports_position_data(
        self,
        global_tracking_name: str,
        position_data: Dict,
        device_time: datetime.datetime,
        navigation_task_id: Optional[int],
    ):
        data = {
            "name": global_tracking_name,
            "time": device_time,
            "latitude": float(position_data["latitude"]),
            "longitude": float(position_data["longitude"]),
            "altitude": float(position_data["altitude"]) * 3.28084,  # feet
            "speed": float(position_data["speed"]),  # knots
            "course": float(position_data["course"]),
            "navigation_task_id": navigation_task_id,
            "traffic_source": "airsports",
        }
        s = json.dumps(data, cls=DateTimeEncoder)
        container = {
            "type": "tracking.data",
            "data": s,
        }
        self._safe_group_send("tracking_airsports", container)

    def contest_results_channel_name(self, contest: "Contest") -> str:
        return "contestresults_{}".format(contest.pk)

    def _safe_send(self, channel_name: str, data: dict):
        """
        Like _safe_group_send but unicasts directly to a single channel by name instead of
        broadcasting to every member of a group. No buffer-and-retry on transient Redis errors
        here (unlike _safe_group_send): a dropped unicast to a channel that's mid-reconnect is
        moot by the time any retry would land, since the consumer's own connect() will re-request
        this same data fresh.
        """
        try:
            async_to_sync(self.channel_layer.send)(channel_name, data)
        except (RedisError, ReadOnlyError) as e:
            logger.warning(f"Failed to send to websocket channel {channel_name} due to Redis error: {e}. Dropping.")
        except Exception as e:
            logger.error(f"Unexpected error in _safe_send for {channel_name}: {e}")

    def transmit_teams(self, contest: "Contest", channel_name: Optional[str] = None):
        from display.models import Team
        from display.serialisers import TeamNestedSerialiser

        teams = Team.objects.filter(contestteam__contest=contest)
        serialiser = TeamNestedSerialiser(teams, many=True)
        data = {
            "type": "contestresults",
            "content": {"type": "contest.teams", "teams": serialiser.data},
        }
        if channel_name:
            self._safe_send(channel_name, data)
        else:
            self._safe_group_send(self.contest_results_channel_name(contest), data)

    def transmit_tasks(self, contest: "Contest", channel_name: Optional[str] = None):
        from display.models import Task
        from display.serialisers import TaskSerialiser

        tasks = Task.objects.filter(contest=contest)
        data = {
            "type": "contestresults",
            "content": {
                "type": "contest.tasks",
                "tasks": TaskSerialiser(tasks, many=True).data,
            },
        }
        if channel_name:
            self._safe_send(channel_name, data)
        else:
            self._safe_group_send(self.contest_results_channel_name(contest), data)

    def transmit_tests(self, contest: "Contest", channel_name: Optional[str] = None):
        from display.models import TaskTest
        from display.serialisers import TaskTestSerialiser

        tests = TaskTest.objects.filter(task__contest=contest)
        data = {
            "type": "contestresults",
            "content": {
                "type": "contest.tests",
                "tests": TaskTestSerialiser(tests, many=True).data,
            },
        }
        if channel_name:
            self._safe_send(channel_name, data)
        else:
            self._safe_group_send(self.contest_results_channel_name(contest), data)

    def transmit_score_update(
        self,
        contest: "Contest",
        team_id: int,
        task_id: int,
        task_test_id: int,
        score_id: Optional[int],
    ):
        from display.models import ContestSummary, TaskSummary, TeamTestScore
        from display.serialisers import (
            TeamTestScoreWithoutReferenceSerialiser,
            TaskSummaryWithoutReferenceSerialiser,
            ContestSummaryWithoutReferenceSerialiser,
        )

        score = TeamTestScore.objects.filter(pk=score_id).first() if score_id is not None else None
        task_summary = TaskSummary.objects.filter(task_id=task_id, team_id=team_id).first()
        contest_summary = ContestSummary.objects.filter(contest=contest, team_id=team_id).first()

        data = {
            "type": "contestresults",
            "content": {
                "type": "score.update",
                "test_score": TeamTestScoreWithoutReferenceSerialiser(score).data if score else None,
                "task_summary": TaskSummaryWithoutReferenceSerialiser(task_summary).data if task_summary else None,
                "contest_summary": ContestSummaryWithoutReferenceSerialiser(contest_summary).data if contest_summary else None,
                "task_test_id": task_test_id,
                "team_id": team_id,
            },
        }
        self._safe_group_send(self.contest_results_channel_name(contest), data)

    def transmit_contest_results(self, contest: "Contest"):
        from display.serialisers import ContestResultsDetailsSerialiser

        # Everyone watching the contest gets the same message: whether a viewer may change the contest comes from
        # contests/<id>/my_permissions/, not from the results
        serialiser = ContestResultsDetailsSerialiser(contest)

        data = {
            "type": "contestresults",
            "content": {"type": "contest.results", "results": serialiser.data},
        }
        self._safe_group_send(self.contest_results_channel_name(contest), data)
