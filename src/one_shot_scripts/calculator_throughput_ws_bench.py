"""Cost of one channel-layer group_send as WebsocketFacade does it (async_to_sync per call) versus over a persistent
event loop, for a group with N fake members. Uses group 'calcperf_bench' only; cleans up after itself."""

import asyncio
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.environ.get("SRC", "/src"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
import django

django.setup()
import redis as redislib
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from live_tracking_map import settings

layer = get_channel_layer()
G = "calcperf_bench"
msg = {
    "type": "tracking.data",
    "data": {
        "type": "position_data",
        "data": json.dumps(
            {
                "positions": [
                    {
                        "latitude": 41.5,
                        "longitude": 1.7,
                        "altitude": 300.0,
                        "time": "2026-12-12T10:00:00Z",
                        "speed": 80.0,
                        "course": 120.0,
                        "progress": 50.0,
                    }
                ]
                * 2,
                "contestant_id": 1,
                "x": "y" * 400,
            }
        ),
    },
}
r = redislib.Redis(settings.REDIS_HOST, settings.REDIS_PORT, 0, password=settings.REDIS_PASSWORD)


def clients():
    return r.info("stats")["total_connections_received"]


loop = asyncio.new_event_loop()
t = threading.Thread(target=loop.run_forever, daemon=True)
t.start()


def persistent_send(g, m):
    asyncio.run_coroutine_threadsafe(layer.group_send(g, m), loop).result()


def drop_bench_queues():
    # channels_redis keys a channel's queue as prefix + name with no separator ("asgispecific.calcperfbench0!"),
    # the group as "asgi:group:calcperf_bench": this matches only this script's keys.
    for key in r.scan_iter("asgi*calcperf*"):
        r.delete(key)


res = []
for n in (0, 10, 100, 300, 1000):
    names = [f"specific.calcperfbench{i}!x" for i in range(n)]
    for nm in names:
        async_to_sync(layer.group_add)(G, nm)
    for label, fn in (
        ("async_to_sync_per_call", lambda: async_to_sync(layer.group_send)(G, msg)),
        ("persistent_loop", lambda: persistent_send(G, msg)),
    ):
        # Each mode starts from empty queues: a fake channel is at its capacity (100) after 100 sends, and an
        # over-capacity channel skips the write, which would make the second mode look cheaper.
        for key in r.scan_iter("asgi*calcperfbench*"):
            r.delete(key)
        k = 100 if n <= 300 else 30
        c0 = clients()
        w0 = time.perf_counter()
        p0 = time.process_time()
        for _ in range(k):
            fn()
        w = (time.perf_counter() - w0) / k * 1000
        p = (time.process_time() - p0) / k * 1000
        res.append(
            {
                "members": n,
                "mode": label,
                "wall_ms": round(w, 2),
                "cpu_ms": round(p, 2),
                "new_redis_conns_per_send": round((clients() - c0) / k, 2),
            }
        )
        print(json.dumps(res[-1]), flush=True)
    for nm in names:
        async_to_sync(layer.group_discard)(G, nm)
    for key in r.scan_iter("asgi*calcperfbench*"):
        r.delete(key)
drop_bench_queues()
