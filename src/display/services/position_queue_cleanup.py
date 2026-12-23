"""
Removes the live position queues (RedisQueue "contestant_processor_queue:<pk>", Redis DB 0) that nobody will read again.

Those lists have no TTL on purpose: under the volatile-lru eviction policy only keys with a TTL can be evicted, and a
queued position must never disappear silently. The calculator empties its queue before it stops, and Redis deletes an
empty list, so normally nothing is left. What is left is the queue of a contestant whose calculator stopped early (a
termination request, a crash) or never ran, and the queue of a contestant that was deleted. Such a list stays in Redis
forever and, because it cannot be evicted, takes memory from what can.

Only the live queues ("<namespace>:<digits>") are swept. The recalculation queues ("<namespace>:override_<pk>") belong to
a recalculation that may run for a long time after the contestant finished; the code that fills them removes them.
"""

import datetime
import logging
import re

from django.utils import timezone

from redis_queue import DEFAULT_NAMESPACE

logger = logging.getLogger(__name__)

# Well past the longest a live calculator can still be draining its queue after finished_by_time: a live_calculator
# task can wait in the broker up to its visibility timeout (25 h, see CELERY_VISIBILITY_TIMEOUT_SECONDS) before it is
# redelivered.
STALE_AFTER = datetime.timedelta(hours=48)

LIVE_QUEUE_PATTERN = re.compile(rf"^{re.escape(DEFAULT_NAMESPACE)}:(\d+)$")


def stale_live_queue_keys(keys, now: datetime.datetime = None) -> list:
    """
    The keys among these that are live position queues of a contestant that no longer exists, or that finished more
    than STALE_AFTER ago and has no calculator running or being dispatched.
    """
    from display.models import Contestant
    from display.utilities.calculator_running_utilities import is_calculator_running, is_dispatch_pending

    now = now or timezone.now()
    by_pk = {}
    for key in keys:
        name = key.decode() if isinstance(key, bytes) else key
        match = LIVE_QUEUE_PATTERN.match(name)
        if match:
            by_pk[int(match.group(1))] = key
    if not by_pk:
        return []
    finished_by = dict(Contestant.objects.filter(pk__in=by_pk).values_list("pk", "finished_by_time"))
    stale = []
    for pk, key in by_pk.items():
        if pk in finished_by and finished_by[pk] > now - STALE_AFTER:
            continue
        if is_calculator_running(pk) or is_dispatch_pending(pk):
            continue
        stale.append(key)
    return stale


def sweep_stale_position_queues(redis_connection, now: datetime.datetime = None) -> int:
    """Deletes the stale live position queues (see stale_live_queue_keys). Returns how many were deleted."""
    keys = list(redis_connection.scan_iter(match=f"{DEFAULT_NAMESPACE}:*", count=500))
    stale = stale_live_queue_keys(keys, now)
    if stale:
        redis_connection.delete(*stale)
        logger.info(f"Deleted {len(stale)} stale live position queues")
    return len(stale)
