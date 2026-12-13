"""
Batches a calculator's position websocket messages for its contestant.

A live calculator (live_processing=True) sends the positions of each input position at once, as they come in real
time. A recalculation or GPX import (live_processing=False) replays a whole flight as fast as it can score it, which
used to be one websocket message per position (thousands, a large part of the run time). It now accumulates the
positions and sends them at most once per RECALCULATION_POSITION_BATCH_SECONDS of wall time, all positions since the
last send in time order, split into messages of at most MAX_POSITIONS_PER_MESSAGE. The viewer's track is the same
continuous track (the frontend appends and sorts the positions of every message); the progress and gate times of a
message are those of the moment it is sent, so the newest. What is unsent goes out when the calculator ends, and
before every full-state score send of a recalculation (see FullStateSendCoalescer), so the positions of a time span
are never sent long after its score entries.

One position is about 250 bytes of JSON, so a full message of 500 positions is about 125 kB, far below what the
channel layer (Redis, no message size limit below 512 MB) accepts.
"""

import logging
import threading
import time
from typing import Callable, List, Optional

logger = logging.getLogger(__name__)

RECALCULATION_POSITION_BATCH_SECONDS = 2.0
MAX_POSITIONS_PER_MESSAGE = 500


class PositionSendBatcher:
    def __init__(
        self,
        contestant,
        websocket_facade,
        live: bool,
        clock: Callable[[], float] = time.monotonic,
        before_send: Optional[Callable[[], None]] = None,
    ):
        self.contestant = contestant
        # Called before every message of a flush (the calculator renews its heartbeat: a flush of several messages, each
        # up to the channel layer's timeout, could otherwise outlast it and let a restart clear the track while this
        # still sends). A live calculator's single message per input position does not need it.
        self.before_send = before_send
        self.websocket_facade = websocket_facade
        self.live = live
        self._clock = clock
        # The main thread adds and sends; the score thread flushes through the coalescer's before-send hook.
        self._lock = threading.RLock()
        self._pending: List = []
        self._last_sent = clock()
        self.messages_sent = 0
        self.positions_sent = 0

    def add(self, positions: List):
        """The positions of one input position, scored. A live calculator sends them at once; else when due."""
        if not positions:
            return
        with self._lock:
            if self.live:
                self._send(positions)
                return
            self._pending.extend(positions)
            if self._clock() - self._last_sent >= RECALCULATION_POSITION_BATCH_SECONDS:
                self.flush()

    def flush(self, time_limit: Optional[float] = None):
        """Sends everything pending, in time order, in messages of at most MAX_POSITIONS_PER_MESSAGE. No message is
        started once `time_limit` seconds are over (the calculator ends; the positions are in the database, where a
        viewer's track is filled in from)."""
        with self._lock:
            pending, self._pending = self._pending, []
            started = self._last_sent = self._clock()
            for index in range(0, len(pending), MAX_POSITIONS_PER_MESSAGE):
                if time_limit is not None and self._clock() - started >= time_limit:
                    logger.warning(
                        "%s: position flush out of time, %d positions not sent", self.contestant, len(pending) - index
                    )
                    return
                chunk = pending[index : index + MAX_POSITIONS_PER_MESSAGE]
                if self.before_send is not None:
                    try:
                        self.before_send()
                    except Exception:
                        logger.exception("%s: before-send callback failed", self.contestant)
                try:
                    self._send(chunk)
                except Exception:
                    logger.exception("%s: could not send %d positions", self.contestant, len(chunk))

    def _send(self, positions: List):
        self.messages_sent += 1
        self.positions_sent += len(positions)
        self.websocket_facade.transmit_navigation_task_position_data(self.contestant, positions)
