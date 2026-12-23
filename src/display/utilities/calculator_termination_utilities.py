"""
A termination request tells a contestant's live calculator to stop, and keeps a new one from starting when the
contestant's positions keep coming (run_live_contestant_calculator, position_processor_process.calculator_process and
ContestantProcessor all read it).

It is state, not a cached value, so it holds until something clears it on purpose (cancel_termination_request): the
restart action, and the recalculations from Traccar, from the stored positions and from an uploaded GPX file
(playback_tools/playback.py), which all clear it just before they run their own calculator. Without a timeout the
cache's default (300 s) applied, and a terminate or reset wore off after five minutes, after which the next position
started a calculator that scored the contestant again.

It lives in the "durable" cache, because the "default" one is flushed on every tracker-processor start
(position_processor.py), which forgot every request on each deploy.

Only a deleted contestant's request gets a lifetime, so the key does not stay for a contestant that no longer exists.
It is given once the delete has committed (shorten_termination_request, from the contestant's post_delete signal through
transaction.on_commit): a delete that rolls back, or a task or contest delete refused because its calculators did not
stop, leaves the contestant with a request that still holds.
"""

import datetime
from typing import Optional

from django.core.cache import caches

KEY_BASE = "CALCULATOR_TERMINATION_REQUESTED"
# For contestants whose delete has committed. A running calculator sees the request within seconds; a deleted contestant
# gets no positions.
DELETION_TERMINATION_TIMEOUT_SECONDS = 3600


def _cache():
    return caches["durable"]


def request_termination(contestant_pk: int, timeout: Optional[float] = None):
    """
    Asks the contestant's calculator to stop and keeps a new one from starting. timeout=None (the default) holds the
    request until cancel_termination_request() clears it.
    """
    _cache().set(f"{KEY_BASE}_{contestant_pk}", datetime.datetime.now(datetime.timezone.utc), timeout=timeout)


def shorten_termination_request(contestant_pk: int):
    """Gives an existing request the deleted contestant's lifetime. Only for a contestant whose delete has committed."""
    _cache().touch(f"{KEY_BASE}_{contestant_pk}", DELETION_TERMINATION_TIMEOUT_SECONDS)


def cancel_termination_request(contestant_pk: int):
    _cache().delete(f"{KEY_BASE}_{contestant_pk}")


def is_termination_requested(contestant_pk: int) -> Optional[datetime.datetime]:
    val = _cache().get(f"{KEY_BASE}_{contestant_pk}")
    if val is True:
        # Fallback for old boolean values in cache
        return datetime.datetime.now(datetime.timezone.utc)
    if isinstance(val, datetime.datetime) and val.tzinfo is None:
        val = val.replace(tzinfo=datetime.timezone.utc)
    return val


class CalculatorsStillRunning(Exception):
    """Live calculators did not stop in time: deleting now would race with what they write."""


def stop_calculators(contestant_pks, timeout_seconds: float = 30.0, poll_seconds: float = 0.5) -> bool:
    """
    Asks the live calculators of these contestants to stop and waits until none of them is running (or the timeout).
    Used before a task or contest is deleted: a calculator that goes on writing scores meanwhile adds rows that the
    delete's collected list does not know about, and the database then refuses to remove the contestant.
    Returns whether all of them had stopped.
    """
    import time

    from display.utilities.calculator_running_utilities import is_calculator_running

    pks = list(contestant_pks)
    running = [pk for pk in pks if is_calculator_running(pk)]
    for pk in running:
        # Without expiry: the delete may still be refused or roll back. A committed contestant delete shortens it.
        request_termination(pk)
    deadline = time.monotonic() + timeout_seconds
    while running and time.monotonic() < deadline:
        time.sleep(poll_seconds)
        running = [pk for pk in running if is_calculator_running(pk)]
    return not running


# MySQL: 1451 a parent row still has children, 1213 deadlock, 1205 lock wait timeout. All can be caused by a calculator
# or the position processor writing while a delete runs, and a second attempt (which collects the rows again) works.
RETRYABLE_DELETE_ERRORS = {1451, 1213, 1205}


def delete_retrying(delete, attempts: int = 3, delay_seconds: float = 2.0):
    """Runs delete(), again if the database refuses it because of a write that raced with it."""
    import time

    from django.db import connection
    from django.db.utils import IntegrityError, OperationalError

    if connection.in_atomic_block:
        # Inside someone else's transaction a refused statement leaves it to be rolled back: a second attempt would
        # run on a broken transaction. Whoever owns the transaction decides whether to try again.
        return delete()
    for attempt in range(1, attempts + 1):
        try:
            return delete()
        except (IntegrityError, OperationalError) as error:
            code = error.args[0] if error.args else None
            if code not in RETRYABLE_DELETE_ERRORS or attempt == attempts:
                raise
            time.sleep(delay_seconds)
