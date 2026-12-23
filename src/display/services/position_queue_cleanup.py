"""
Removes the live position queues (RedisQueue "contestant_processor_queue:<pk>", Redis DB 0) that nobody will read again.

Those lists have no TTL on purpose: under the volatile-lru eviction policy only keys with a TTL can be evicted, and a
queued position must never disappear silently. The calculator empties its queue before it stops, and Redis deletes an
empty list, so normally nothing is left. What is left is the queue of a contestant whose calculator stopped early (a
termination request, a crash) or never ran, and the queue of a contestant that was deleted. Such a list stays in Redis
forever and, because it cannot be evicted, takes memory from what can.

Only the live queues ("<namespace>:<digits>") are swept. A recalculation's queue ("<namespace>:override_<pk>_<run id>")
is removed by the recalculation and has a TTL besides (playback_tools/playback.py).
"""

import datetime
import logging
import re

import redis_lock
from django.utils import timezone

from redis_queue import DEFAULT_NAMESPACE

logger = logging.getLogger(__name__)

# A queue is only removed when nothing can still need it: the contestant was deleted, its calculator has finished, or it
# finished so long ago that no calculator task can still be waiting for it, even one held up through a long worker
# outage (a live_calculator task waits in the broker up to its 25 h visibility timeout before it is redelivered).
STALE_AFTER = datetime.timedelta(days=7)

# The lock add_positions_to_calculator (position_processor_process.py) holds while it decides to dispatch a calculator
# and appends the first positions. Same name, same Redis DB (2).
# Taken without waiting: a busy lock means a dispatch is deciding right now, and the next sweep looks again. (Waiting
# would BLPOP on the lock's signal list, which races redis-py's default 5 s socket timeout.)
DISPATCH_LOCK_NAME = "calculator_dispatch_{pk}"

LIVE_QUEUE_PATTERN = re.compile(rf"^{re.escape(DEFAULT_NAMESPACE)}:(\d+)$")


def _live_queues(keys) -> dict:
    """{contestant pk: key} of the live position queues among these keys."""
    by_pk = {}
    for key in keys:
        name = key.decode() if isinstance(key, bytes) else key
        match = LIVE_QUEUE_PATTERN.match(name)
        if match:
            by_pk[int(match.group(1))] = key
    return by_pk


def _nothing_needs_it(pk: int, now: datetime.datetime) -> bool:
    """No calculator is running or being dispatched, and the contestant is deleted, finished calculating, or long over."""
    from display.models import Contestant
    from display.utilities.calculator_running_utilities import is_calculator_running, is_dispatch_pending

    if is_calculator_running(pk) or is_dispatch_pending(pk):
        return False
    contestant = Contestant.objects.filter(pk=pk).values("finished_by_time", "contestanttrack__calculator_finished")
    contestant = contestant.first()
    if contestant is None:
        return True
    return (
        bool(contestant["contestanttrack__calculator_finished"]) or contestant["finished_by_time"] < now - STALE_AFTER
    )


def sweep_stale_position_queues(redis_connection, lock_connection, now: datetime.datetime = None) -> int:
    """
    Deletes the live position queues nothing needs any more (see _nothing_needs_it). [redis_connection] is Redis DB 0,
    [lock_connection] DB 2, where the dispatch locks are. Each queue is checked again, and deleted, under the
    contestant's dispatch lock, so that a dispatch deciding at the same time cannot lose the positions it appends.
    Returns how many queues were deleted.
    """
    now = now or timezone.now()
    candidates = _live_queues(redis_connection.scan_iter(match=f"{DEFAULT_NAMESPACE}:*", count=500))
    deleted = 0
    for pk, key in candidates.items():
        if not _nothing_needs_it(pk, now):
            continue
        lock = redis_lock.Lock(lock_connection, DISPATCH_LOCK_NAME.format(pk=pk))
        if not lock.acquire(blocking=False):
            continue
        try:
            if _nothing_needs_it(pk, now):
                redis_connection.delete(key)
                deleted += 1
        finally:
            lock.release()
    if deleted:
        logger.info(f"Deleted {deleted} stale live position queues")
    return deleted
