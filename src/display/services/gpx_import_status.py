"""Whether the scoring of an uploaded track (display.tasks.import_gpx_track) failed.

The task logs and swallows what goes wrong, and nothing in the database tells a track that failed from one that is still
queued. So the task notes a failure here (cache, no model change), as display.services.flight_order_status does for flight
orders, and the status of the test flights reads it.
"""

import logging
from typing import Optional

from django.core.cache import cache

logger = logging.getLogger(__name__)

MARKER_TIMEOUT_SECONDS = 7 * 24 * 3600


def _key(contestant_pk: int) -> str:
    return f"gpx_import_failed_{contestant_pk}"


def record_gpx_import_failure(contestant_pk: int, reason: str) -> None:
    """Never fails the caller: the marker is only a convenience."""
    try:
        cache.set(_key(contestant_pk), reason, MARKER_TIMEOUT_SECONDS)
    except Exception:
        logger.warning(f"Could not record the failed import of contestant {contestant_pk}", exc_info=True)


def clear_gpx_import_failure(contestant_pk: int) -> None:
    try:
        cache.delete(_key(contestant_pk))
    except Exception:
        logger.warning(f"Could not clear the failed import of contestant {contestant_pk}", exc_info=True)


def gpx_import_failure(contestant_pk: int) -> Optional[str]:
    """Why the last import of a track for the contestant failed, or None."""
    try:
        return cache.get(_key(contestant_pk))
    except Exception:
        logger.warning(f"Could not read the failed import of contestant {contestant_pk}", exc_info=True)
        return None
