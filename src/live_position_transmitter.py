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
# nothing that happens to one position may end it. Failures are logged and the position skipped; only a
# sustained run of failures is escalated to an error (one Sentry event per outage, not one per position).
FAILURE_ERROR_THRESHOLD = 5
MAX_BACKOFF_SECONDS = 5.0
# The loop runs outside the request cycle, so Django's CONN_MAX_AGE/CONN_HEALTH_CHECKS (applied by
# close_old_connections on request signals) never apply; do it ourselves, before database lookups.
DB_CLEANUP_INTERVAL_SECONDS = 10.0


class _Transmitter:
    def __init__(self, websocket_facade):
        self.websocket_facade = websocket_facade
        self.person_cache = {}
        self.contestant_cache = {}
        self.last_reset = datetime.datetime.now()
        self._last_db_cleanup = 0.0

    def _clean_database_connections(self):
        now = time.monotonic()
        if now - self._last_db_cleanup >= DB_CLEANUP_INTERVAL_SECONDS:
            self._last_db_cleanup = now
            close_old_connections()

    def fetch_person(self, person_or_contestant):
        try:
            person = self.person_cache[person_or_contestant]
        except KeyError:
            self._clean_database_connections()
            person = Person.objects.get(app_tracking_id=person_or_contestant)
            self.person_cache[person_or_contestant] = person
            logger.info(f"Found person for live position {person}")
        return person

    def fetch_contestant(self, person_or_contestant):
        try:
            contestant = self.contestant_cache[person_or_contestant]
        except KeyError:
            self._clean_database_connections()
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
            logger.info(f"Found contestant for live position {contestant}")
            self.contestant_cache[person_or_contestant] = contestant
        return contestant

    def handle(self, item):
        """Transmit one queued position. May raise; the caller logs, backs off and carries on."""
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


def _run_step(queue, transmitter: _Transmitter, consecutive_failures: int):
    """
    One loop step. Returns (keep_running, consecutive_failures). Never raises except for KeyboardInterrupt/SystemExit.
    """
    try:
        item = queue.get()
        if item is None:  # explicit stop sentinel
            return False, consecutive_failures
        transmitter.handle(item)
        return True, 0
    except Exception as exc:
        consecutive_failures += 1
        if isinstance(exc, DatabaseError):
            # Do not keep using a possibly dead connection; the next lookup reconnects.
            try:
                connections.close_all()
            except Exception:
                logger.warning("Live position transmitter: failed to close database connections", exc_info=True)
        if consecutive_failures == FAILURE_ERROR_THRESHOLD:
            logger.exception(
                f"Live position transmitter: {consecutive_failures} consecutive failures, skipping positions"
            )
        else:
            logger.warning(
                f"Live position transmitter: skipped a position ({consecutive_failures} consecutive failures): "
                f"{exc!r}",
                exc_info=consecutive_failures < FAILURE_ERROR_THRESHOLD,
            )
        time.sleep(min(0.1 * 2 ** (consecutive_failures - 1), MAX_BACKOFF_SECONDS))
        return True, consecutive_failures


def live_position_transmitter_process(queue):
    websocket_facade = WebsocketFacade()
    django.db.connections.close_all()
    transmitter = _Transmitter(websocket_facade)
    consecutive_failures = 0
    keep_running = True
    while keep_running:
        keep_running, consecutive_failures = _run_step(queue, transmitter, consecutive_failures)
