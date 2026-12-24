"""
Where a calculator's results go: the database and the websocket.

The calculators and ContestantProcessor's scoring code are the same whether a flight is scored live or replayed (a
recalculation from Traccar, a GPX import). They hand every result to the CalculatorOutput chosen when the
ContestantProcessor is constructed, which alone decides how it is written and published:

- LiveCalculatorOutput (live_processing=True): every result is written to the database and published at once, as it
  always was. The idempotent restart of a live calculator depends on that: what a calculator scored before it was
  stopped is in the database, and its successor skips it. A replay that does not start from a clean track
  (live_processing=False without recalculate, which continues where an earlier run stopped; not used in production)
  writes at once for the same reason, and only sends in batches.
- BatchCalculatorOutput (live_processing=False, recalculate=True: recalculation, GPX import): it always starts from an
  empty score log (ContestantProcessor resets the track). A replay scores a whole flight in seconds,
  and writing each score log entry, annotation, gate score and total on its own was a large part of its run time (and
  every change of the total recomputed the task's and the contest's results). It keeps them in memory and writes them
  in a few bulk statements at each flush: before every full-state websocket send (which is built from the database),
  before the processor reads its score back from the database, and when the calculator ends, also after a crash. The
  results tables are written once, when the calculator ends: the team's test score is set from the track's committed
  score (as every change of a live calculator keeps it), and through its signals the task's and the contest's results
  follow. Setting it, rather than adding what was buffered, cannot count twice and takes in what an organiser
  removed meanwhile.

Positions are saved in bulk in both modes (ContestantProcessor decides when). Their websocket messages go out at once
when live and in batches in a replay (PositionSendBatcher); the full-state score messages are coalesced over a short
interval when live and a longer one in a replay (FullStateSendCoalescer). Both are created here, for the mode.

The actual gate times (ActualGateTime, at most one row per gate, written by the Orchestrator) are written at once in
both modes, so they are in the database whenever a score message is built from it.
"""

import datetime
import logging
import threading
import time
import unicodedata
from typing import Callable, List, Optional

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.utils import IntegrityError

from display.calculators.full_state_send_coalescer import (
    ANNOTATIONS,
    BASIC_INFORMATION,
    SCORE_LOG,
    FullStateSendCoalescer,
)
from display.calculators.position_send_batcher import PositionSendBatcher
from display.models import ContestantReceivedPosition, GateCumulativeScore, ScoreLogEntry, TrackAnnotation
from display.utilities.db_retry import retry_on_lock_timeout

logger = logging.getLogger(__name__)

# The fields of a score log entry that are not part of its identity: a repeated entry updates them (see
# ScoreLogEntry.get_or_create_and_push).
SCORE_LOG_ENTRY_DEFAULT_FIELDS = ("string", "offset_string", "times_string", "score_type", "score_kind")
SCORE_LOG_ENTRY_KEY = ("contestant", "time", "gate", "message", "points", "planned", "actual", "type")


def calculator_output(
    contestant,
    live: bool,
    recalculate: bool = False,
    websocket_facade=None,
    contestant_track=None,
    on_contestant_deleted: Optional[Callable[[], None]] = None,
    heartbeat: Optional[Callable[[], None]] = None,
    clock: Callable[[], float] = time.monotonic,
) -> "CalculatorOutput":
    """The output for a live calculator, or for a replay (live=False): a recalculation or GPX import (recalculate),
    which starts from a clean track."""
    output_class = BatchCalculatorOutput if not live and recalculate else LiveCalculatorOutput
    return output_class(
        contestant, websocket_facade, contestant_track, on_contestant_deleted, heartbeat, live_sends=live, clock=clock
    )


class CalculatorOutput:
    """What the scoring code calls, the same in both modes. See the module docstring."""

    # Called before every full-state send (a recalculation writes and sends what is pending first); none when live.
    _before_full_state_send: Optional[Callable[[], None]] = None

    def __init__(
        self,
        contestant,
        websocket_facade=None,
        contestant_track=None,
        on_contestant_deleted: Optional[Callable[[], None]] = None,
        heartbeat: Optional[Callable[[], None]] = None,
        live_sends: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.contestant = contestant
        # A live calculator sends its positions at once and its full-state messages after a short interval; a replay
        # in batches, and after a longer interval.
        self.live = live_sends
        # When the flight is over (Orchestrator.flight_ended) a live calculator ends, and a replay stores the rest of
        # its positions unscored: some recalculations delete the stored positions and rebuild the track from them.
        self.keeps_track_after_flight_end = not live_sends
        self._contestant_track = contestant_track
        # Called (never with a lock of this output held) when a write finds the contestant deleted.
        self.on_contestant_deleted = on_contestant_deleted or (lambda: None)
        # Renews the calculator's heartbeat before every websocket send of a flush, until stop_heartbeat(); also
        # before each message the facade sends again from its retry buffer (one call can send many).
        self._heartbeat = heartbeat
        if websocket_facade is not None:
            websocket_facade.before_buffered_send = self._renew_heartbeat
        self.position_sends = PositionSendBatcher(
            contestant, websocket_facade, live=self.live, clock=clock, before_send=self._renew_heartbeat
        )
        self.full_state_sends = FullStateSendCoalescer(
            contestant,
            websocket_facade,
            live=self.live,
            clock=clock,
            before_each_send=self._before_full_state_send,
            heartbeat=self._renew_heartbeat,
        )

    def _renew_heartbeat(self):
        heartbeat = self._heartbeat
        if heartbeat is not None:
            heartbeat()

    def stop_heartbeat(self):
        """The calculator has terminated or failed: what is still sent must not mark it running again."""
        self._heartbeat = None

    @property
    def contestant_track(self):
        """The processor's own track instance (its score is kept up to date), or the contestant's."""
        return self._contestant_track if self._contestant_track is not None else self.contestant.contestanttrack

    def save_positions(self, positions: List[ContestantReceivedPosition]):
        """
        Bulk-inserts positions, reporting the contestant deleted instead of raising if the contestant was deleted
        since these positions were computed (the processor only refreshes its contestant every
        CONTESTANT_REFRESH_INTERVAL, so a deletion can otherwise go undetected until an insert referencing the
        now-missing contestant_id hits an IntegrityError, see GH #707).
        """
        try:
            ContestantReceivedPosition.objects.bulk_create(positions)
        except IntegrityError:
            logger.info(f"{self.contestant}: Contestant deleted during position save, terminating")
            self.on_contestant_deleted()

    def send_positions(self, positions: List[ContestantReceivedPosition]):
        """The positions of one input position, scored."""
        self.position_sends.add(positions)

    def flight_ended_at_landing(self, delay: datetime.timedelta):
        """The flight ended at a landing gate (Orchestrator.flight_ended_at_landing). A live calculator brings the
        contestant's finished-by time forward to now, as it always did, so organisers and the rest of the application
        see the flight finished; a replay leaves it (it is not scoring, and a replay runs long after the flight). The
        current value is read first, so that a newer, earlier deadline an organiser set is kept. A failure is logged and
        ignored: the calculator always finishes its shutdown."""
        if not self.live:
            return
        try:
            now = datetime.datetime.now(datetime.timezone.utc)
            self.contestant.refresh_from_db(fields=["finished_by_time"])
            if self.contestant.finished_by_time + delay > now:
                self.contestant.finished_by_time = now
                self.contestant.save(update_fields=["finished_by_time"])
                logger.info(f"{self.contestant}: landed, finished-by time brought forward to {now}")
        except Exception:
            logger.exception("%s: could not bring the finished-by time forward after the landing", self.contestant)

    def ensure_gate_score(self, gate_name: str) -> bool:
        """The gate has a score message: it gets a cumulative score (0 at first). False if the contestant is gone."""
        raise NotImplementedError

    def record_score_entry(self, **fields) -> tuple:
        """The score log entry, and whether it is new (False: the same entry was already recorded, see
        ScoreLogEntry.get_idempotency_fields; its other fields are updated)."""
        raise NotImplementedError

    def add_to_gate_score(self, gate_name: str, points: float):
        raise NotImplementedError

    def add_annotation(self, **fields):
        """A track annotation; its score_log_entry is the entry record_score_entry returned."""
        raise NotImplementedError

    def add_to_total(self, points: float):
        """Adds to the contestant's score (and the team's test score of the task, if it has one)."""
        raise NotImplementedError

    def refresh_quality(self):
        """A quality task: the contestant's raw values, and the task scores, follow from the score log."""
        raise NotImplementedError

    def flush(self):
        """Writes what is pending. A live calculator has written everything already."""

    def finish(self):
        """The calculator ends (also after a crash): writes everything, the results tables included."""


class LiveCalculatorOutput(CalculatorOutput):
    """Writes every result at once (and publishes it at once, when live)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.gate_scores = {}  # Cache for GateCumulativeScore objects

    def ensure_gate_score(self, gate_name: str) -> bool:
        if gate_name not in self.gate_scores:
            try:
                gate_score, _ = GateCumulativeScore.objects.get_or_create(gate=gate_name, contestant=self.contestant)
                self.gate_scores[gate_name] = gate_score
            except (ObjectDoesNotExist, IntegrityError):
                # Contestant has been deleted since this position was computed (self.contestant is only
                # refreshed every CONTESTANT_REFRESH_INTERVAL, see GH #707). Terminate rather than retrying
                # this get_or_create - and hitting the same FK violation - on every subsequent gate crossing
                # until the next refresh notices the deletion.
                logger.info(f"{self.contestant}: Contestant deleted during score update, terminating")
                return False
        return True

    def record_score_entry(self, **fields) -> tuple:
        return ScoreLogEntry.get_or_create_and_push(**fields)

    def add_to_gate_score(self, gate_name: str, points: float):
        gate_score = self.gate_scores[gate_name]
        gate_score.points += points
        try:
            # save(update_fields=...) raises NotUpdated from inside its own
            # atomic(savepoint=False) block, which - with no savepoint of its own to unwind
            # to - marks the *enclosing* transaction for rollback (connection.needs_rollback).
            # Without our own savepoint here, the recovery queries in the except block below
            # would immediately fail with TransactionManagementError instead of running.
            # Wrapping the save in its own atomic() creates a real savepoint, so a NotUpdated
            # here only unwinds to that savepoint and leaves the rest of the transaction usable.
            with transaction.atomic():
                gate_score.save(update_fields=["points"])
        except GateCumulativeScore.NotUpdated:
            # The row was deleted concurrently - e.g. an organizer used delete_score_item
            # (views.py) to remove the only ScoreLogEntry for this gate, which deletes the
            # GateCumulativeScore row too. self.gate_scores is a per-process cache that's
            # never invalidated when a *different* request/process deletes the row out from
            # under it, so the cached object here no longer corresponds to a real row.
            # Recreate it seeded with just this increment, not the stale cached total.
            gate_score, recreated = GateCumulativeScore.objects.get_or_create(
                gate=gate_name, contestant=self.contestant, defaults={"points": points}
            )
            if not recreated:
                # Another thread/process already recreated it between our failed save and
                # this get_or_create - same safe increment-then-save as the normal path, and
                # the same savepoint reasoning applies if it races again.
                gate_score.points += points
                with transaction.atomic():
                    gate_score.save(update_fields=["points"])
            self.gate_scores[gate_name] = gate_score

    def add_annotation(self, **fields):
        TrackAnnotation.create_and_push(**fields)

    def add_to_total(self, points: float):
        self.contestant_track.increment_score(points)

    def refresh_quality(self):
        from display.services.task_scoring import refresh_contestant_quality

        refresh_contestant_quality(self.contestant)


def _collation_insensitive(text: str) -> str:
    """Text as the database's unique constraint compares it (utf8mb4_0900_ai_ci: ignoring case and accents)."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(character for character in decomposed if not unicodedata.combining(character)).casefold()


def score_log_entry_key(time, gate, message, points, planned, actual, type) -> tuple:
    """The identity of a score log entry (ScoreLogEntry.get_idempotency_fields, without the contestant), compared as
    the database compares it."""
    return (
        time,
        _collation_insensitive(gate),
        _collation_insensitive(message),
        points,
        planned,
        actual,
        _collation_insensitive(type),
    )


def _entry_key(entry: ScoreLogEntry) -> tuple:
    return score_log_entry_key(
        entry.time, entry.gate, entry.message, entry.points, entry.planned, entry.actual, entry.type
    )


def _add_in_order(value: float, increments: List[float]) -> float:
    """value + each increment, one after the other: the same floating point result as adding them one at a time."""
    for increment in increments:
        value += increment
    return value


def _increment_track_score(track_pk: int, increments: List[float]) -> Optional[float]:
    """Adds the increments to the track's score, in order (in the caller's transaction); the new score, or None if the
    track is gone."""
    from display.models import ContestantTrack

    score = ContestantTrack.objects.select_for_update().filter(pk=track_pk).values_list("score", flat=True).first()
    if score is None:
        return None
    score = _add_in_order(score, increments)
    ContestantTrack.objects.filter(pk=track_pk).update(score=score)
    return score


@retry_on_lock_timeout()
def _set_team_test_score_from_track(track_pk: int, team, task_test):
    """The team's test score is the track's score, as every score change of a live calculator keeps it (its signals
    update the task's and the contest's results). Saved only when it differs; running it again changes nothing."""
    from display.models import ContestantTrack, TeamTestScore

    with transaction.atomic():
        score = ContestantTrack.objects.select_for_update().filter(pk=track_pk).values_list("score", flat=True).first()
        if score is None:
            return
        team_test_score, created = TeamTestScore.objects.get_or_create(
            team=team, task_test=task_test, defaults={"points": score}
        )
        if not created and team_test_score.points != score:
            team_test_score.points = score
            team_test_score.save(update_fields=["points"])


class BatchCalculatorOutput(CalculatorOutput):
    """
    Keeps the results in memory and writes them in bulk at each flush (see the module docstring). What is in the
    database after a flush is what a live calculator would have written for the same score messages, starting from the
    empty score log of a recalculation.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Held while the pending results change and while they are written. The score thread records them; a flush
        # also runs on the main thread (before a full-state send it requests, at the end). Never held while calling
        # into the coalescer or the termination callback (both have locks of their own, taken in the other order).
        self._lock = threading.RLock()
        # Every entry of this run by its identity: the deduplication get_or_create does against the database.
        self._entries = {}
        self._pending_entries: List[ScoreLogEntry] = []
        # Each annotation with its entry (which may not be written yet)
        self._pending_annotations: List[tuple] = []
        self._gate_scores = {}
        self._new_gate_scores: List[GateCumulativeScore] = []
        self._changed_gate_scores = {}
        # What was added to each of those since it was last written: a gate score an organiser deleted meanwhile is
        # recreated from these, as a live calculator does.
        self._gate_increments = {}
        self._pending_total: List[float] = []
        # The track's score changed since the results tables were last written.
        self._results_pending = False
        self._quality_refresh_pending = False
        # Set by the first finish(): what is recorded afterwards (the score thread of a crashed calculator still
        # finishing its queue) is written at once.
        self._finishing = False
        self.flushes = 0

    def _before_full_state_send(self):
        self.position_sends.flush()
        self.flush()

    def ensure_gate_score(self, gate_name: str) -> bool:
        with self._lock:
            if gate_name not in self._gate_scores:
                gate_score = GateCumulativeScore(gate=gate_name, contestant=self.contestant)
                self._gate_scores[gate_name] = gate_score
                self._new_gate_scores.append(gate_score)
        return True

    def record_score_entry(self, **fields) -> tuple:
        defaults = {field: fields.pop(field, "") for field in SCORE_LOG_ENTRY_DEFAULT_FIELDS}
        entry = ScoreLogEntry(**fields, **defaults)
        key = _entry_key(entry)
        with self._lock:
            existing = self._entries.get(key)
            if existing is None:
                self._entries[key] = entry
                self._pending_entries.append(entry)
            else:
                dirty_fields = [field for field, value in defaults.items() if getattr(existing, field) != value]
                for field in dirty_fields:
                    setattr(existing, field, defaults[field])
                if dirty_fields and existing.pk is not None:
                    existing.save(update_fields=dirty_fields)
        if existing is not None:
            if dirty_fields:
                self.full_state_sends.request(SCORE_LOG)
            return existing, False
        self.full_state_sends.request(SCORE_LOG)
        self._write_now_if_finishing()
        return entry, True

    def add_to_gate_score(self, gate_name: str, points: float):
        with self._lock:
            gate_score = self._gate_scores[gate_name]
            gate_score.points += points
            if gate_score.pk is not None:
                self._changed_gate_scores[gate_name] = gate_score
                self._gate_increments.setdefault(gate_name, []).append(points)
        self._write_now_if_finishing()

    def add_annotation(self, **fields):
        with self._lock:
            entry = fields.pop("score_log_entry")
            self._pending_annotations.append((TrackAnnotation(**fields), entry))
        self.full_state_sends.request(ANNOTATIONS)
        self._write_now_if_finishing()

    def add_to_total(self, points: float):
        if points == 0:
            return
        with self._lock:
            self._pending_total.append(points)
        self.full_state_sends.request(BASIC_INFORMATION)
        self._write_now_if_finishing()

    def refresh_quality(self):
        # Rebuilt from the score log, so once, when everything is written, gives what every entry's refresh gives.
        with self._lock:
            self._quality_refresh_pending = True
        self._write_now_if_finishing()

    def _write_now_if_finishing(self):
        if not self._finishing:
            return
        try:
            self.finish()
        except Exception:
            # The caller goes on recording the rest of its score message; what failed stays pending, for the next
            # finish().
            logger.exception("%s: writing a result recorded after the end failed", self.contestant)

    def flush(self):
        deleted = False
        with self._lock:
            entries, self._pending_entries = self._pending_entries, []
            annotations, self._pending_annotations = self._pending_annotations, []
            new_gate_scores, self._new_gate_scores = self._new_gate_scores, []
            changed_gate_scores, self._changed_gate_scores = self._changed_gate_scores, {}
            gate_increments, self._gate_increments = self._gate_increments, {}
            total, self._pending_total = self._pending_total, []
            if not (entries or annotations or new_gate_scores or changed_gate_scores or total):
                return
            self.flushes += 1
            try:
                with transaction.atomic():
                    score, gate_scores_written = self._write(
                        entries, annotations, new_gate_scores, changed_gate_scores, gate_increments, total
                    )
            except Exception as error:
                # Nothing was written: it is all still pending, for the next flush.
                for entry in entries:
                    entry.pk = None
                    entry._state.adding = True
                for gate_score in new_gate_scores:
                    gate_score.pk = None
                self._pending_entries[:0] = entries
                self._pending_annotations[:0] = annotations
                self._new_gate_scores[:0] = new_gate_scores
                self._changed_gate_scores = {**changed_gate_scores, **self._changed_gate_scores}
                for gate_name, increments in self._gate_increments.items():
                    gate_increments[gate_name] = gate_increments.get(gate_name, []) + increments
                self._gate_increments = gate_increments
                self._pending_total[:0] = total
                if not isinstance(error, IntegrityError) or self._contestant_exists():
                    raise
                deleted = True
            else:
                for gate_score in new_gate_scores:
                    gate_score._state.adding = False
                for gate_name, (pk, points) in gate_scores_written.items():
                    gate_score = self._gate_scores[gate_name]
                    gate_score.pk = pk
                    gate_score.points = points
                if score is not None:
                    self.contestant_track.score = score
                    self._results_pending = True
        if deleted:
            logger.info(f"{self.contestant}: Contestant deleted during score update, terminating")
            self.on_contestant_deleted()

    def _contestant_exists(self) -> bool:
        return type(self.contestant).objects.filter(pk=self.contestant.pk).exists()

    def _write(self, entries, annotations, new_gate_scores, changed_gate_scores: dict, gate_increments: dict, total):
        """Writes the pending results (in a transaction). Returns the track's new score if it changed, and the gate
        scores written to (updated, or recreated if they had been deleted meanwhile), by gate: (primary key, points)."""
        self._insert_entries(entries)
        if annotations:
            for annotation, entry in annotations:
                # Set here, not when the annotation was made: its entry may have been written only now, or written
                # again after a flush that was rolled back.
                annotation.score_log_entry_id = entry.pk
            TrackAnnotation.objects.bulk_create([annotation for annotation, _ in annotations])
        if new_gate_scores:
            GateCumulativeScore.objects.bulk_create(new_gate_scores)
            # MySQL does not return the primary keys; gate and contestant are unique.
            pks = dict(
                GateCumulativeScore.objects.filter(
                    contestant=self.contestant, gate__in=[gate_score.gate for gate_score in new_gate_scores]
                ).values_list("gate", "pk")
            )
            for gate_score in new_gate_scores:
                gate_score.pk = pks[gate_score.gate]
        written = {}
        if changed_gate_scores:
            # What is stored, locked: the increments are added to it, not to the total cached here, which does not
            # know of an organiser's removal since the last flush (as a live calculator's increments, written at once,
            # never miss one).
            stored = dict(
                GateCumulativeScore.objects.select_for_update()
                .filter(pk__in=[gate_score.pk for gate_score in changed_gate_scores.values()])
                .values_list("pk", "points")
            )
            updated = []
            for gate_name, gate_score in changed_gate_scores.items():
                increments = gate_increments.get(gate_name, [])
                if gate_score.pk in stored:
                    points = _add_in_order(stored[gate_score.pk], increments)
                    updated.append(GateCumulativeScore(pk=gate_score.pk, points=points))
                    written[gate_name] = (gate_score.pk, points)
                else:
                    written[gate_name] = self._recreate_gate_score(gate_name, increments)
            if updated:
                GateCumulativeScore.objects.bulk_update(updated, ["points"])
        score = _increment_track_score(self.contestant_track.pk, total) if total else None
        return score, written

    def _recreate_gate_score(self, gate_name: str, increments: List[float]) -> tuple:
        """
        The gate's score was deleted while this ran (an organiser removed the gate's only entry, see
        administrative_penalties.py): recreated from what was added since, not from the stale total, as
        LiveCalculatorOutput.add_to_gate_score does.
        """
        gate_score, created = GateCumulativeScore.objects.get_or_create(
            gate=gate_name, contestant=self.contestant, defaults={"points": _add_in_order(0.0, increments)}
        )
        if not created:
            gate_score.points = _add_in_order(gate_score.points, increments)
            gate_score.save(update_fields=["points"])
        return gate_score.pk, gate_score.points

    def _insert_entries(self, entries: List[ScoreLogEntry]):
        """Inserts the entries in one statement and gives them their primary keys (MySQL does not return them, so they
        are read back by the entries' identity, which the database keeps unique)."""
        if not entries:
            return
        try:
            with transaction.atomic():
                ScoreLogEntry.objects.bulk_create(entries)
        except IntegrityError:
            if not self._contestant_exists():
                raise
            # The database counts an entry the same as one it has (it compares text a little differently from
            # score_log_entry_key, or another writer added it): written one at a time, as get_or_create does.
            logger.warning(f"{self.contestant}: score log entries already in the database, writing them one at a time")
            for entry in entries:
                lookup = ScoreLogEntry.get_idempotency_fields(**{f: getattr(entry, f) for f in SCORE_LOG_ENTRY_KEY})
                defaults = {field: getattr(entry, field) for field in SCORE_LOG_ENTRY_DEFAULT_FIELDS}
                entry.pk = ScoreLogEntry.objects.get_or_create(**lookup, defaults=defaults)[0].pk
                entry._state.adding = False
            return
        inserted = {}
        rows = ScoreLogEntry.objects.filter(contestant=self.contestant, time__in={entry.time for entry in entries})
        # Newest first: an older row of the same identity (with a planned or actual time of None, which the unique
        # constraint does not compare) is not one of these.
        rows = rows.order_by("-pk")
        for pk, *identity in rows.values_list("pk", "time", "gate", "message", "points", "planned", "actual", "type"):
            inserted.setdefault(score_log_entry_key(*identity), pk)
        for entry in entries:
            entry.pk = inserted[_entry_key(entry)]
            entry._state.adding = False

    def finish(self):
        """
        Writes everything, then the results tables: the team's test score is set from the track's score, and a quality
        task's scores are recomputed from the score log. Each step counts as done only once it succeeded, and doing it
        again changes nothing, so a failed finish can simply be called again.
        """
        self._finishing = True
        self.flush()
        navigation_task = self.contestant.navigation_task
        with self._lock:
            results_pending, self._results_pending = self._results_pending, False
        if results_pending and hasattr(navigation_task, "tasktest"):
            try:
                _set_team_test_score_from_track(
                    self.contestant_track.pk, self.contestant.team, navigation_task.tasktest
                )
            except Exception:
                self._results_pending = True
                raise
        with self._lock:
            quality_pending, self._quality_refresh_pending = self._quality_refresh_pending, False
        if quality_pending:
            from display.services.task_scoring import refresh_contestant_quality

            try:
                refresh_contestant_quality(self.contestant)
            except Exception:
                self._quality_refresh_pending = True
                raise
