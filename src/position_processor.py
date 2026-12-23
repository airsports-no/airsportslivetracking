import json
import logging
from logging.config import dictConfig
import os
import threading
import time
from multiprocessing import Process, Queue

import log_configuration
import probes
import child_supervision

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
    import django

    django.setup()

from traccar_facade import Traccar
from django.core.cache import cache
from django.db import connections

from position_processor_process import initial_processor, LAST_DEBUG_KEY
from live_position_transmitter import live_position_transmitter_process
from calculator_pool_scaler import run_forever as run_calculator_pool_scaler, scaling_enabled

import websocket
from sentry_sdk.integrations.logging import ignore_logger

# websocket-client logs its own ERROR for every refused or lost connection (Traccar restarting), which Sentry turns
# into an issue per retry. Our on_error() logs these as warnings, and a persistent outage is reported once as an
# ERROR by the connection-count check below; the library's own records stay in the logs but are not sent to Sentry.
ignore_logger("websocket")

dictConfig(log_configuration.LOG_CONFIGURATION)


logger = logging.getLogger(__name__)

FAILED_TRACCAR_CONNECTION_COUNT_LIMIT = 10
DEBUG_INTERVAL = 60
transmitter_queue = Queue()
processing_queue = Queue()

received_messages = 0
failed_traccar_connection_count = 0

disconnected_time = None


def print_messages_debug():
    global received_messages
    try:
        logger.debug(
            f"Received {received_messages} messages last {DEBUG_INTERVAL:1f} seconds ({(received_messages / DEBUG_INTERVAL):.2f} m/s)"
        )
        received_messages = 0
    finally:
        threading.Timer(DEBUG_INTERVAL, print_messages_debug).start()


def on_message(ws, message):
    global received_messages, failed_traccar_connection_count
    failed_traccar_connection_count = 0
    data = json.loads(message)
    received_messages += 1
    # for item in data.get("positions", []):
    #     logger.debug(f"Received position ID {item['id']} for device ID {item['deviceId']}")
    processing_queue.put(data)


def on_error(ws, error):
    # Also called for an ordinary lost connection (e.g. Traccar restarting); the main loop reconnects.
    # A persistent outage is reported once as an ERROR by check_connection() and the connection-count
    # error below, so this is only a warning (Sentry turns ERROR logs into issues, WARNING stays a breadcrumb).
    logger.warning(f"Websocket error: {error}")


def on_close(ws, *args, **kwargs):
    global disconnected_time
    disconnected_time = time.time()
    print(f"### closed {disconnected_time=} ###")


def on_open(ws):
    global disconnected_time
    disconnected_time = None
    logger.info(f"Websocket connected, {disconnected_time=}")


CONNECTION_CHECK_INTERVAL = 30


def check_connection():
    """
    Used in the main process. Always schedules its next run, even when the check itself raises: a single
    Redis timeout in cache.get() used to end this timer chain for good, so the liveness file went stale
    and Kubernetes restarted the processor although Redis had recovered within seconds.
    """
    try:
        _check_connection()
    except Exception:
        # One unhealthy tick: the liveness file is not refreshed. A single blip is harmless because the next
        # tick, 30 s later, refreshes it well within is_alive's 90 s; a sustained failure lets it go stale and
        # Kubernetes restarts the pod.
        logger.exception("Connection check failed, not refreshing the liveness file this tick")
    finally:
        threading.Timer(CONNECTION_CHECK_INTERVAL, check_connection).start()


def _check_connection():
    last_debug = cache.get(LAST_DEBUG_KEY)
    # Checked first on every tick so a dead child is logged (once) whatever else is wrong; a dead
    # initial_processor is exactly what makes the heartbeat below go stale.
    children_ok = child_supervision.children_healthy()
    if (
        (disconnected_time and time.time() - disconnected_time > 300)
        or not last_debug
        or (time.time() - last_debug > 300)
    ):
        logger.debug("Something is fishy")
        if disconnected_time and time.time() - disconnected_time > 300:
            logger.error(
                f"Websocket has not been connected for 5 minutes, setting liveness probe to false to force a restart. {disconnected_time=}"
            )
        if not last_debug:
            logger.error("Last debug time is not in the cache, setting liveness to false")
        elif time.time() - last_debug > 300:
            logger.error(f"Last debug time is {time.time()-last_debug} seconds old, setting liveness to false")
        probes.liveness(False)
    elif not children_ok:
        # Stays failing on every tick, so the liveness file is never rewritten.
        probes.liveness(False)
    else:
        probes.liveness(True)


def reset_startup_state():
    """
    What the processor resets when it starts (every deploy and Spot preemption): its database connections and its
    own heartbeat, nothing else in the cache.

    There used to be a cache.clear() here (since the initial commit). It wiped the whole shared Django cache: the
    live calculators' CALCULATOR_RUNNING_* heartbeats (so the pool scaler saw nothing running and could shrink the
    pool under running calculators, and a contestant could be given a second calculator), termination requests,
    contest_list_version and every other process's entries. Nothing else this process keeps in the cache needs a
    reset: the last_seen_* markers are meant to survive a restart (they drop positions Traccar sends again), and the
    contestant lookup cache (position_processor_process.contestant_cache) lives in memory and starts empty.
    """
    connections.close_all()
    # Fresh, so check_connection()'s first tick does not see a stale heartbeat from before the restart.
    cache.set(LAST_DEBUG_KEY, time.time(), 10 * DEBUG_INTERVAL)


headers = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/51.0.2704.103 Safari/537.36"
}

headers["Upgrade"] = "websocket"

if __name__ == "__main__":
    """
    Incoming positions are first sent to the initial processor. The person or contestant is then forwarded  to the live
    position transmitter process, which feeds the air sports data feed for partners (SafeSky).
    """
    reset_startup_state()
    child_supervision.start_child(
        "live_position_transmitter",
        Process(
            target=live_position_transmitter_process,
            args=(transmitter_queue,),
            daemon=True,
            name="live_position_transmitter",
        ),
    )

    logger.info("Creating initial processor")
    child_supervision.start_child(
        "initial_processor",
        Process(
            target=initial_processor,
            args=(processing_queue, transmitter_queue),
            daemon=False,
            name="initial_processor",
        ),
    )

    # Scales the live-calculator Deployment's replica count from
    # Contestant.tracker_start_time (see calculator_pool_scaler.py's module
    # docstring). run_forever() returns immediately when scaling is disabled
    # (always the case in docker-compose/dev, no cluster to call), which would
    # look like a death to child_supervision, so it is only started when enabled.
    if scaling_enabled():
        child_supervision.start_child(
            "calculator_pool_scaler",
            Process(
                target=run_calculator_pool_scaler,
                daemon=True,
                name="calculator_pool_scaler",
            ),
        )
    else:
        logger.info("Calculator pool scaling is disabled, not starting the scaler")

    probes.readiness(True)
    check_connection()
    print_messages_debug()
    failed_connecting_count = 0
    while True:
        disconnected_time = time.time()
        try:
            traccar = Traccar.create_from_configuration()
            cookies = traccar.session.cookies.get_dict()
        except Exception as error:
            # Retried every 5 seconds, so a single failure (Traccar restarting) is only a warning; an ERROR is
            # raised once, when the failure has persisted.
            logger.warning("Connection error connecting to traccar: %s: %s", type(error).__name__, error)
            failed_connecting_count += 1
            if failed_connecting_count == FAILED_TRACCAR_CONNECTION_COUNT_LIMIT:
                logger.error("Failed connecting to traccar %d consecutive times", failed_connecting_count)
            time.sleep(5)
            continue
        failed_connecting_count = 0
        websocket.enableTrace(False)
        logger.info("Initiating session and getting cookie")
        ws = websocket.WebSocketApp(
            "ws://{}/api/socket".format(traccar.address),
            on_message=on_message,
            on_error=on_error,
            on_close=on_close,
            on_open=on_open,
            header=headers,
            cookie="; ".join(["%s=%s" % (i, j) for i, j in cookies.items()]),
        )
        ws.run_forever(ping_interval=55)
        failed_traccar_connection_count += 1
        logger.warning(f"Websocket terminated for {failed_traccar_connection_count} consecutive time, restarting")
        time.sleep(5)
