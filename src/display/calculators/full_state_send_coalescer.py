"""
Coalesces a calculator's full-state websocket messages for its contestant.

Every score log entry used to send the contestant's complete score log (with the gates' results), all their track
annotations and their basic information (the track's state and score) over the websocket, each rebuilt from the
database: well over 100 ms an entry, several times over when entries come in bursts (a calculator catching up, a
recalculation). The messages stay complete on purpose - a viewer who lost a message is brought fully up to date by the
next one - so they are not turned into deltas; they are only sent less often:

- A live calculator sends each kind of message at once when it has not sent it in the last
  SCORE_SEND_COALESCE_SECONDS (an isolated entry goes out as promptly as before), and otherwise once that interval is
  over (trailing edge, see ContestantProcessor.score_updater_thread, which polls even when no further entry comes).
- A recalculation (live_processing=False: "recalculate from Traccar", GPX import) sends them every
  RECALCULATION_PROGRESS_SEND_SECONDS of wall time, so an organiser watching sees the progress, and at the end.
- The calculator flushes whatever is unsent when it ends, so the final state always goes out.

Each send is built from the database at the moment it is sent, so it always carries the complete current state.
"""

import logging
import math
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

SCORE_SEND_COALESCE_SECONDS = 2.0
RECALCULATION_PROGRESS_SEND_SECONDS = 5.0
# A calculator's final flush starts no further send after this long (one send can take up to the channel layer's own
# timeout), so a calculator whose sends hang still ends.
FINAL_FLUSH_TIME_LIMIT_SECONDS = 20.0

SCORE_LOG = "score_log"
ANNOTATIONS = "annotations"
BASIC_INFORMATION = "basic_information"
FULL_STATE_KINDS = (SCORE_LOG, ANNOTATIONS, BASIC_INFORMATION)


class FullStateSendCoalescer:
    def __init__(
        self,
        contestant,
        websocket_facade,
        live: bool,
        clock: Callable[[], float] = time.monotonic,
        before_each_send: Optional[Callable[[], None]] = None,
        heartbeat: Optional[Callable[[], None]] = None,
    ):
        self.contestant = contestant
        # Called before every send (the calculator renews its heartbeat, so a flush of several kinds, each send up to
        # the channel layer's timeout, cannot outlast it and let a restart clear the track while this still sends).
        self.heartbeat = heartbeat
        # Called before every send (a recalculation flushes its pending positions, so they do not arrive long after
        # the score entries of their time span).
        self.before_each_send = before_each_send
        self.websocket_facade = websocket_facade
        self.live = live
        self.interval = SCORE_SEND_COALESCE_SECONDS if live else RECALCULATION_PROGRESS_SEND_SECONDS
        self._clock = clock
        # Held across the send itself: two threads (the score thread and run(), whose calculators update the track)
        # must not send the same kind out of order. Reentrant: a send never requests another, but stays safe if it does.
        self._lock = threading.RLock()
        self._dirty: set = set()
        # A live calculator sends the first message of each kind at once; a recalculation only after the first interval.
        never = -math.inf if live else clock()
        self._last_sent = {kind: never for kind in FULL_STATE_KINDS}
        self.sends = {kind: 0 for kind in FULL_STATE_KINDS}

    def _send(self, kind: str, before_send: Optional[Callable[[], None]] = None):
        """
        Sends the complete current state of one kind. Called with the lock held. The kind stays pending until a send
        succeeds; a failed one is tried again after the interval (the attempt counts as the last send) or at the flush.
        """
        if self.heartbeat is not None:
            try:
                self.heartbeat()
            except Exception:
                logger.exception("%s: renewing the heartbeat failed", self.contestant)
        if self.before_each_send is not None:
            try:
                self.before_each_send()
            except Exception:
                # What the send would be built from is not all written: not sent, the kind stays pending, and the
                # attempt counts as the last send (tried again after the interval, or at the flush).
                logger.exception("%s: flushing before the send failed, %s not sent", self.contestant, kind)
                self._last_sent[kind] = self._clock()
                return
        if before_send is not None:
            try:
                before_send()
            except Exception:
                logger.exception("%s: before-send callback failed", self.contestant)
        self._last_sent[kind] = self._clock()
        self.sends[kind] += 1
        try:
            if kind == SCORE_LOG:
                self.websocket_facade.transmit_score_log_entry(self.contestant, immediate=True)
            elif kind == ANNOTATIONS:
                self.websocket_facade.transmit_annotations(self.contestant, immediate=True)
            else:
                self.websocket_facade.transmit_basic_information(self.contestant, immediate=True)
        except Exception:
            # Building the state failed (the database, ...): the scoring goes on, and the kind stays pending.
            logger.exception("%s: could not send the %s", self.contestant, kind)
            return
        self._dirty.discard(kind)

    def _due(self, kind: str, now: float) -> bool:
        return now - self._last_sent[kind] >= self.interval

    def request(self, kind: str):
        """The state of `kind` changed: send it now if that is allowed, else mark it for the next poll or flush."""
        with self._lock:
            self._dirty.add(kind)
            if self._due(kind, self._clock()):
                self._send(kind)

    def poll(self):
        """Sends the kinds that changed and whose interval is over (the trailing edge of a burst)."""
        with self._lock:
            now = self._clock()
            for kind in FULL_STATE_KINDS:
                if kind in self._dirty and self._due(kind, now):
                    self._send(kind)

    def flush(self, before_send: Optional[Callable[[], None]] = None, time_limit: Optional[float] = None):
        """
        Sends every kind that changed since it was last sent, now (the calculator ends). `before_send` is called
        before each send (the calculator renews its heartbeat); no send is started once `time_limit` seconds are over.
        """
        with self._lock:
            started = self._clock()
            for kind in FULL_STATE_KINDS:
                if kind not in self._dirty:
                    continue
                if time_limit is not None and self._clock() - started >= time_limit:
                    logger.warning("%s: final flush out of time, %s not sent", self.contestant, sorted(self._dirty))
                    return
                self._send(kind, before_send)

    def send_all_now(self):
        """Sends every kind now, changed or not (the periodic refresh that heals a viewer who lost a message)."""
        with self._lock:
            for kind in FULL_STATE_KINDS:
                self._send(kind)

    def seconds_until_due(self) -> Optional[float]:
        """How long until the next pending send is due (0 if one already is), or None if nothing is pending."""
        with self._lock:
            if not self._dirty:
                return None
            now = self._clock()
            return max(0.0, min(self._last_sent[kind] + self.interval - now for kind in self._dirty))
