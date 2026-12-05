import datetime
import logging
import time

import django
from django.core.exceptions import ObjectDoesNotExist
from django.db import Error as DatabaseError
from django.db import close_old_connections, connections

from display.models import Person, Contestant
from live_tracking_map.settings import LIVE_POSITION_TRANSMITTER_CACHE_RESET_INTERVAL, EXTERNAL_TRAFFIC_MAX_AGE_SECONDS
from position_processor_process import PERSON_TYPE
from websocket_channels import WebsocketFacade

logger = logging.getLogger(__name__)

# This process has no supervision (see position_processor.py: nothing notices or restarts a dead child), so
# nothing that happens to one position may end it. The queue it drains is an unbounded multiprocessing.Queue
# that the position processor fills continuously, so a position that cannot be sent is dropped at once: the loop
# never sleeps or retries per item. Only the logging is rate-limited, by time.
#
# Log at most one warning per interval during an outage, one error once it has lasted this long.
OUTAGE_WARNING_INTERVAL_SECONDS = 30.0
OUTAGE_ERROR_AFTER_SECONDS = 60.0
# After a database error for an aircraft, do not touch the database for it again for this long.
DB_FAILURE_MEMORY_SECONDS = 5.0
# The loop runs outside the request cycle, so Django's CONN_MAX_AGE/CONN_HEALTH_CHECKS (applied by
# close_old_connections on request signals) never apply; do it ourselves, before database lookups.
DB_CLEANUP_INTERVAL_SECONDS = 10.0


def _now() -> float:
    """Monotonic clock; patched in tests."""
    return time.monotonic()


class _DatabaseRecentlyFailed(Exception):
    """Raised instead of querying the database again for a key whose lookup failed moments ago."""


class _OutageLog:
    """Turns a stream of per-position failures into a few log lines per outage."""

    def __init__(self):
        self.started = None
        self.last_failure = None
        self.last_logged = None
        self.skipped_since_log = 0
        self.skipped_total = 0
        self.error_logged = False

    def failure(self, exc: Exception):
        now = _now()
        self.skipped_since_log += 1
        self.skipped_total += 1
        self.last_failure = now
        if self.started is None:
            self.started = now
            self.last_logged = now
            self.error_logged = False
            self.skipped_since_log = 0
            logger.warning(f"Live position transmitter: skipping a position, outage started: {exc!r}", exc_info=exc)
            return
        if not self.error_logged and now - self.started >= OUTAGE_ERROR_AFTER_SECONDS:
            self.error_logged = True
            self.last_logged = now
            self.skipped_since_log = 0
            logger.error(
                f"Live position transmitter: failing for {now - self.started:.0f}s, "
                f"{self.skipped_total} positions skipped, latest: {exc!r}",
                exc_info=exc,
            )
        elif now - self.last_logged >= OUTAGE_WARNING_INTERVAL_SECONDS:
            self.last_logged = now
            logger.warning(
                f"Live position transmitter: still failing, {self.skipped_since_log} positions skipped "
                f"in the last {OUTAGE_WARNING_INTERVAL_SECONDS:.0f}s, latest: {exc!r}"
            )
            self.skipped_since_log = 0

    def success(self):
        if self.started is None:
            return
        now = _now()
        # Cache hits keep succeeding during a database outage; only call it over once failures have stopped.
        if now - self.last_failure < DB_FAILURE_MEMORY_SECONDS:
            return
        logger.info(
            f"Live position transmitter: recovered after {self.last_failure - self.started:.0f}s, "
            f"{self.skipped_total} positions skipped"
        )
        self.__init__()


class _Transmitter:
    def __init__(self, websocket_facade):
        self.websocket_facade = websocket_facade
        self.person_cache = {}
        self.contestant_cache = {}
        self.last_reset = datetime.datetime.now()
        self._last_db_cleanup = 0.0
        self._database_failed_until = {}
        self.outage = _OutageLog()

    def _before_database_lookup(self, key):
        now = _now()
        until = self._database_failed_until.get(key)
        if until is not None:
            if now < until:
                raise _DatabaseRecentlyFailed(key)
            del self._database_failed_until[key]
        if now - self._last_db_cleanup >= DB_CLEANUP_INTERVAL_SECONDS:
            self._last_db_cleanup = now
            close_old_connections()

    def _database_failed(self, key):
        self._database_failed_until[key] = _now() + DB_FAILURE_MEMORY_SECONDS

    def fetch_person(self, person_or_contestant):
        try:
            person = self.person_cache[person_or_contestant]
        except KeyError:
            key = (PERSON_TYPE, person_or_contestant)
            self._before_database_lookup(key)
            try:
                person = Person.objects.get(app_tracking_id=person_or_contestant)
            except DatabaseError:
                self._database_failed(key)
                raise
            self.person_cache[person_or_contestant] = person
            logger.info(f"Found person for live position {person}")
        return person

    def fetch_contestant(self, person_or_contestant):
        try:
            contestant = self.contestant_cache[person_or_contestant]
        except KeyError:
            key = ("contestant", person_or_contestant)
            self._before_database_lookup(key)
            try:
                contestant = (
                    Contestant.objects.filter(pk=person_or_contestant)
                    .select_related(
                        "navigation_task",
                        "team",
                        "team__crew",
                        "team__crew__member1",
                        "team__crew__member2",
                        "team__aeroplane",
                    )
                    .first()
                )
            except DatabaseError:
                self._database_failed(key)
                raise
            logger.info(f"Found contestant for live position {contestant}")
            self.contestant_cache[person_or_contestant] = contestant
        return contestant

    def handle(self, item):
        """Transmit one queued position. May raise; the caller logs (rate-limited) and carries on."""
        (
            data_type,
            person_or_contestant,
            position_data,
            device_time,
            is_simulator,
        ) = item
        if (datetime.datetime.now() - self.last_reset).total_seconds() > LIVE_POSITION_TRANSMITTER_CACHE_RESET_INTERVAL:
            self.person_cache = {}
            self.contestant_cache = {}
            self.last_reset = datetime.datetime.now()

        navigation_task_id = None
        global_tracking_name = None
        if data_type == PERSON_TYPE:
            try:
                person = self.fetch_person(person_or_contestant)
                global_tracking_name = person.app_aircraft_registration
            except ObjectDoesNotExist:
                # Not cached, as before: an unknown person is looked up again on the next position.
                pass
        else:
            contestant = self.fetch_contestant(person_or_contestant)
            if contestant is not None:
                global_tracking_name = contestant.team.aeroplane.registration
                if contestant.navigation_task.everything_public:
                    navigation_task_id = contestant.navigation_task_id
        now = datetime.datetime.now(datetime.timezone.utc)
        if (
            global_tracking_name is not None
            and not is_simulator
            and now < device_time + datetime.timedelta(seconds=EXTERNAL_TRAFFIC_MAX_AGE_SECONDS)
        ):
            self.websocket_facade.transmit_airsports_position_data(
                global_tracking_name,
                position_data,
                device_time,
                navigation_task_id,
            )


def _run_step(queue, transmitter: _Transmitter) -> bool:
    """
    One loop step; returns False when the loop should stop. Never raises except for KeyboardInterrupt/SystemExit,
    and never sleeps: a position that fails is dropped.
    """
    try:
        item = queue.get()  # blocks while the queue is empty
        if item is None:  # explicit stop sentinel
            return False
        transmitter.handle(item)
        transmitter.outage.success()
    except Exception as exc:
        if isinstance(exc, DatabaseError):
            # Do not keep using a possibly dead connection; the next (allowed) lookup reconnects.
            try:
                connections.close_all()
            except Exception:
                logger.warning("Live position transmitter: failed to close database connections", exc_info=True)
        transmitter.outage.failure(exc)
    return True


def live_position_transmitter_process(queue):
    websocket_facade = WebsocketFacade()
    django.db.connections.close_all()
    transmitter = _Transmitter(websocket_facade)
    while _run_step(queue, transmitter):
        pass
