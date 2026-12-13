"""Replay a recorded track through the real ContestantProcessor (live_processing=True) as fast as it will go.
Usage: python drive.py <contestant_pk> <track.json> [--profile out.prof] [--silent] [--minutes N] [--traccar-latency S]
       [--recalculate] [--dump-score-log out.json] [--coalesce-seconds S]
--silent: pre-store the positions so the whole replay is the 'silent catch-up' path of an idempotent restart.
--recalculate: the recalculation / GPX import path instead (live_processing=False, recalculate=True, as playback.py).
--dump-score-log: write the final score log, annotations (with their entries), gate scores, actual gate times,
  score, results tables and last websocket message of each kind to a file, to compare two runs.
--coalesce-seconds: override SCORE_SEND_COALESCE_SECONDS (0: every score log entry sends at once, as a live calculator
  in real time does when its entries are further apart than the interval).
TIMERS=1 also times the per-score-entry path (score log / annotation writes and their full-state websocket sends)."""

import argparse
import cProfile
import datetime
import json
import os
import resource
import sys
import time

sys.path.insert(0, os.environ.get("SRC", "/src"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
import django

django.setup()
from django.db import connection

import traccar_facade
from display.calculators.contestant_processor import ContestantProcessor
from display.models import Contestant, ContestantReceivedPosition
from redis_queue import RedisEmpty, RedisQueue

ap = argparse.ArgumentParser()
ap.add_argument("pk", type=int)
ap.add_argument("track")
ap.add_argument("--profile")
ap.add_argument("--silent", action="store_true")
ap.add_argument("--minutes", type=float, default=0)
ap.add_argument("--traccar-latency", type=float, default=0.0)
ap.add_argument("--start", default="")
ap.add_argument("--recalculate", action="store_true")
ap.add_argument("--dump-score-log")
ap.add_argument("--coalesce-seconds", type=float)
a = ap.parse_args()

stats = {"traccar_calls": 0}


def fake_get_positions(self, device_id, start, finish):
    stats["traccar_calls"] += 1
    time.sleep(a.traccar_latency)
    return []


traccar_facade.Traccar.get_positions_for_device_id = fake_get_positions
traccar_facade.Traccar.get_device_ids_for_contestant = lambda self, c: []

c = Contestant.objects.get(pk=a.pk)
pts = [p for p in json.load(open(a.track)) if not p.get("interpolated")]
pts.sort(key=lambda p: p["time"])
if a.start:
    pts = [p for p in pts if p["time"] >= a.start]
if a.minutes:
    t0 = datetime.datetime.fromisoformat(pts[0]["time"].replace("Z", "+00:00"))
    pts = [
        p
        for p in pts
        if datetime.datetime.fromisoformat(p["time"].replace("Z", "+00:00"))
        < t0 + datetime.timedelta(minutes=a.minutes)
    ]

if len(pts) < 2:
    sys.exit(f"Only {len(pts)} positions selected (--start {a.start!r}, --minutes {a.minutes}): nothing to replay")

# clean state
c.reset_track_and_score()
c.contestanttrack.calculator_finished = False
c.contestanttrack.save()
q = RedisQueue(str(c.pk))
while True:
    try:
        q.pop()
    except RedisEmpty:
        break
msgs = []
for i, p in enumerate(pts):
    dt = datetime.datetime.fromisoformat(p["time"].replace("Z", "+00:00"))
    msgs.append(
        {
            "id": i,
            "deviceId": 1,
            "attributes": {"course": p["course"], "batteryLevel": 50},
            "device_time": dt,
            "server_time": dt,
            "latitude": p["latitude"],
            "longitude": p["longitude"],
            "altitude": p["altitude"],
            "speed": p["speed"],
        }
    )
if a.silent:
    ContestantReceivedPosition.objects.bulk_create(
        [c.generate_position_block_for_contestant(m, m["device_time"]) for m in msgs]
    )
for m in msgs:
    q.append(m)
q.append(None)
span = (msgs[-1]["device_time"] - msgs[0]["device_time"]).total_seconds()

profs = []
if a.profile:
    orig_thread = ContestantProcessor.score_updater_thread

    def prof_thread(self):
        pr = cProfile.Profile()
        profs.append(pr)
        pr.enable()
        try:
            orig_thread(self)
        finally:
            pr.disable()

    pass  # py3.12+: cProfile (sys.monitoring) sees all threads

# count queries on all threads
qcount = {"n": 0, "t": 0.0}


def wrapper(execute, sql, params, many, context):
    t = time.perf_counter()
    try:
        return execute(sql, params, many, context)
    finally:
        qcount["n"] += 1
        qcount["t"] += time.perf_counter() - t


from django.db.backends.signals import connection_created


def install(sender, connection, **kw):
    connection.execute_wrappers.append(wrapper)


connection_created.connect(install)
connection.execute_wrappers.append(wrapper)
# count websocket sends
from websocket_channels import WebsocketFacade

ws = {"n": 0, "t": 0.0, "bytes": 0}
# The last message of each type, and the number of positions sent, for --dump-score-log
last_ws_messages = {}
ws_positions = {"n": 0}
orig_send = WebsocketFacade._safe_group_send


def counted_send(self, k, d):
    t = time.perf_counter()
    try:
        return orig_send(self, k, d)
    finally:
        ws["n"] += 1
        ws["t"] += time.perf_counter() - t
        ws["bytes"] += len(str(d))
        if isinstance(d, dict):
            data = d.get("data")
            if isinstance(data, dict) and "type" in data:  # tracking messages: {"data": {"type", "data": "<json>"}}
                last_ws_messages[data["type"]] = data.get("data")
                if data["type"] == "position_data":
                    ws_positions["n"] += len(json.loads(data["data"]).get("positions", []))
            content = d.get("content")
            if isinstance(content, dict) and "type" in content:  # results messages: {"content": {"type": "score.update"}}
                last_ws_messages[content["type"]] = content


WebsocketFacade._safe_group_send = counted_send

timers = {}


def timed(owner, name, label=None):
    fn = getattr(owner, name)
    label = label or f"{owner.__name__}.{name}"

    def w(*args, **kw):
        t = time.perf_counter()
        c0 = time.thread_time()
        try:
            return fn(*args, **kw)
        finally:
            e = timers.setdefault(label, [0, 0.0, 0.0])
            e[0] += 1
            e[1] += time.perf_counter() - t
            e[2] += time.thread_time() - c0

    setattr(owner, name, w)


if os.environ.get("TIMERS"):
    from display.calculators import backtracking_and_procedure_turns as bt
    from display.calculators.orchestrator import Orchestrator
    from display.utilities import coordinate_utilities
    from display.utilities.task_types import get_calculators_for_task

    timed(Orchestrator, "calculate_score")
    timed(Orchestrator, "report_calculator_danger_level")
    for cls in get_calculators_for_task(c.navigation_task):
        for m in ("calculate_enroute", "calculate_outside_route"):
            if m in cls.__dict__:
                timed(cls, m)
    timed(coordinate_utilities.Projector, "project_point")
    timed(WebsocketFacade, "transmit_navigation_task_position_data")
    timed(WebsocketFacade, "transmit_seconds_to_crossing_time_and_crossing_estimate")
    timed(WebsocketFacade, "_safe_group_send")
    timed(ContestantProcessor, "save_positions")
    timed(ContestantProcessor, "refresh_scores")
    timed(ContestantProcessor, "update_score_from_thread")
    # The per-score-entry path: database writes, the full-state websocket sends and what they are built from
    from display.models import ContestantTrack, ScoreLogEntry, TrackAnnotation
    from display.services import gate_results

    timed(ScoreLogEntry, "get_or_create_and_push")
    timed(ScoreLogEntry, "push")
    timed(TrackAnnotation, "create_and_push")
    timed(TrackAnnotation, "push")
    timed(ContestantTrack, "increment_score")
    timed(WebsocketFacade, "transmit_score_log_entry")
    timed(WebsocketFacade, "transmit_annotations")
    timed(WebsocketFacade, "transmit_basic_information")
    timed(WebsocketFacade, "transmit_gate_score_entry")
    timed(gate_results, "gate_results_for")
    import websocket_channels

    timed(websocket_channels, "generate_contestant_data_block")
    try:  # the coalesced full-state sends (absent before they were coalesced)
        from display.calculators.full_state_send_coalescer import FullStateSendCoalescer

        timed(FullStateSendCoalescer, "_send")
    except ImportError:
        pass
    original_find_closest_leg = bt.find_closest_leg_to_point

    def timed_find_closest_leg(*args, **kwargs):
        start, cpu_start = time.perf_counter(), time.thread_time()
        try:
            return original_find_closest_leg(*args, **kwargs)
        finally:
            entry = timers.setdefault("find_closest_leg_to_point", [0, 0.0, 0.0])
            entry[0] += 1
            entry[1] += time.perf_counter() - start
            entry[2] += time.thread_time() - cpu_start

    bt.find_closest_leg_to_point = timed_find_closest_leg
cpu0 = time.process_time()
w0 = time.perf_counter()
if a.coalesce_seconds is not None:
    from display.calculators import full_state_send_coalescer

    full_state_send_coalescer.SCORE_SEND_COALESCE_SECONDS = a.coalesce_seconds
if a.recalculate:
    proc = ContestantProcessor(c, live_processing=False, recalculate=True)
else:
    proc = ContestantProcessor(c, live_processing=True)
main_prof = cProfile.Profile() if a.profile else None
if main_prof:
    main_prof.enable()
proc.run()
if main_prof:
    main_prof.disable()
wall = time.perf_counter() - w0
cpu = time.process_time() - cpu0
n = len(msgs)
c.contestanttrack.refresh_from_db()
print(
    json.dumps(
        {
            "positions": n,
            "track_span_s": span,
            "wall_s": round(wall, 2),
            "cpu_s": round(cpu, 2),
            "ms_wall_per_pos": round(1000 * wall / n, 2),
            "ms_cpu_per_pos": round(1000 * cpu / n, 2),
            "realtime_factor": round(span / wall, 1),
            "db_queries": qcount["n"],
            "db_time_s": round(qcount["t"], 2),
            "ws_sends": ws["n"],
            "ws_time_s": round(ws["t"], 2),
            "ws_MB": round(ws["bytes"] / 1e6, 1),
            "traccar_calls": stats["traccar_calls"],
            "score": c.contestanttrack.score,
            "maxrss_MB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        }
    )
)
for k, (n_, w_, c_) in sorted(timers.items(), key=lambda kv: -kv[1][1]):
    print(f"TIMER {k:70s} n={n_:6d} wall={w_:7.2f}s cpu={c_:7.2f}s per_call_ms={1000 * w_ / max(n_, 1):7.3f}")
if a.dump_score_log:
    from display.models import (
        ActualGateTime,
        ContestSummary,
        GateCumulativeScore,
        ScoreLogEntry,
        TaskSummary,
        TeamTestScore,
        TrackAnnotation,
    )

    fields = ("time", "gate", "type", "message", "string", "points", "planned", "actual")
    fields += ("offset_string", "times_string", "score_type", "score_kind")
    entries = list(ScoreLogEntry.objects.filter(contestant=c).order_by("time", "pk").values("pk", *fields))
    entry_index = {entry.pop("pk"): index for index, entry in enumerate(entries)}

    def without_volatile(message):
        """A websocket message without what differs between two runs of the same flight (ids, send times)."""
        if message is None:
            return None
        if isinstance(message, str):
            message = json.loads(message)
        volatile = {"msg_id", "id", "pk", "score_log_entry", "score_log_entry_id", "contestant", "contestant_id", "score_version"}
        volatile |= {"track_version", "calculator_received_time", "websocket_transmitted_time", "server_time"}

        def strip(value):
            if isinstance(value, dict):
                return {k: strip(v) for k, v in value.items() if k not in volatile}
            if isinstance(value, list):
                return [strip(v) for v in value]
            return value

        return strip(message)

    annotations = []
    for annotation in (
        TrackAnnotation.objects.filter(contestant=c)
        .order_by("time", "pk")
        .values("time", "gate", "gate_type", "type", "message", "latitude", "longitude", "score_log_entry_id")
    ):
        entry_id = annotation.pop("score_log_entry_id")  # differs between runs: the entry's index instead
        annotations.append({**annotation, "score_log_entry": entry_index.get(entry_id)})

    with open(a.dump_score_log, "w") as f:
        json.dump(
            {
                "score": c.contestanttrack.score,
                "score_log": entries,
                "annotations": annotations,
                "gate_cumulative_scores": list(
                    GateCumulativeScore.objects.filter(contestant=c).order_by("gate").values("gate", "points")
                ),
                "actual_gate_times": list(
                    ActualGateTime.objects.filter(contestant=c).order_by("gate").values("gate", "time")
                ),
                "team_test_scores": list(
                    TeamTestScore.objects.filter(team=c.team, task_test__task__contest=c.navigation_task.contest)
                    .order_by("pk")
                    .values("task_test__name", "points")
                ),
                "task_summaries": list(
                    TaskSummary.objects.filter(team=c.team, task__contest=c.navigation_task.contest)
                    .order_by("pk")
                    .values("task__name", "points")
                ),
                "contest_summaries": list(
                    ContestSummary.objects.filter(team=c.team, contest=c.navigation_task.contest).values("points")
                ),
                "websocket_positions_sent": ws_positions["n"],
                "last_websocket_messages": {
                    kind: without_volatile(message)
                    for kind, message in sorted(last_ws_messages.items())
                    if kind != "position_data"
                },
            },
            f,
            default=str,
            indent=1,
        )
if a.profile:
    main_prof.dump_stats(a.profile)
    for i, pr in enumerate(profs):
        pr.dump_stats(a.profile + f".thread{i}")
