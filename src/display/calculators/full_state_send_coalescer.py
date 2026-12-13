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

SCORE_LOG = "score_log"
ANNOTATIONS = "annotations"
BASIC_INFORMATION = "basic_information"
FULL_STATE_KINDS = (SCORE_LOG, ANNOTATIONS, BASIC_INFORMATION)


class FullStateSendCoalescer:
    def __init__(self, contestant, websocket_facade, live: bool, clock: Callable[[], float] = time.monotonic):
        self.contestant = contestant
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

    def _send(self, kind: str):
        """Sends the complete current state of one kind. Called with the lock held."""
        self._dirty.discard(kind)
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
            # The next change (or the periodic refresh) sends the state again; the scoring goes on.
            logger.exception("%s: could not send the %s", self.contestant, kind)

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

    def flush(self):
        """Sends every kind that changed since it was last sent, now (the calculator ends)."""
        with self._lock:
            for kind in FULL_STATE_KINDS:
                if kind in self._dirty:
                    self._send(kind)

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
