import React, { forwardRef, useState } from 'react';
import { recalculateWithStartTime } from '../api';
import { currentStartingPointValue, scheduledStartingPoint } from '../utils';

interface RecalculateStartTimeModalProps {
  contestId: number;
  navigationTaskId: number;
  contestantId: number;
  /** The flight's take-off time (ISO): with its minutes to the starting point it gives the time the field opens with. */
  takeoffTime: string;
  /** The flight's own minutes from take-off to the starting point: the server derives a new take-off time with them. */
  minutesToStartingPoint: number;
  onRecalculated: () => void;
}

// Local-time input, converted to an absolute instant via the browser's own time zone - the
// datetime-local input type carries no time zone of its own, so `new Date(value)` interprets it
// against the browser's local zone, which may differ from the contest's own time zone.
const RecalculateStartTimeModal = forwardRef<HTMLDialogElement, RecalculateStartTimeModalProps>(
  ({ contestId, navigationTaskId, contestantId, takeoffTime, minutesToStartingPoint, onRecalculated }, ref) => {
    const currentValue = currentStartingPointValue(takeoffTime, minutesToStartingPoint);
    const [value, setValue] = useState(currentValue);
    // Opens with the flight's own starting-point time, also after the flight was moved (here) or the dialog closed
    // unsent (handleClose)
    const [valueFor, setValueFor] = useState(currentValue);
    if (valueFor !== currentValue) {
      setValueFor(currentValue);
      setValue(currentValue);
    }
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const handleClose = () => {
      setValue(currentValue);
      setError(null);
    };

    const handleSubmit = async (event: React.FormEvent) => {
      event.preventDefault();
      if (!value) return;
      // Unchanged: the exact instant, which the server recognises and keeps the flight's own times for. A wall-clock
      // round trip could move it (by an hour in the hour repeated when daylight saving time ends) or lose milliseconds.
      const unchanged = value === currentValue ? scheduledStartingPoint(takeoffTime, minutesToStartingPoint) : null;
      const startingPointTime = unchanged ?? new Date(value);
      if (Number.isNaN(startingPointTime.getTime())) {
        setError('Enter a valid date and time');
        return;
      }
      setBusy(true);
      setError(null);
      try {
        await recalculateWithStartTime(contestId, navigationTaskId, contestantId, startingPointTime.toISOString());
        (ref as React.RefObject<HTMLDialogElement>).current?.close();
        // The contestant is replaced with a new one (new pk) sharing the same schedule slot -
        // onRefresh() re-fetches the whole navigation task, whose contestant_set will already
        // reflect the replacement.
        onRecalculated();
      } catch (err: any) {
        setError(err.message || 'Failed to recalculate with a new start time');
      } finally {
        setBusy(false);
      }
    };

    return (
      <dialog ref={ref} className="modal" onClose={handleClose}>
        <div className="modal-box">
          <form method="dialog">
            <button
              type="button"
              className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2"
              onClick={() => (ref as React.RefObject<HTMLDialogElement>).current?.close()}
            >
              ✕
            </button>
          </form>
          <h3 className="font-bold text-lg">Recalculate with new start time</h3>
          <p className="py-2 text-sm text-gray-500">
            Replaces this contestant with a new one sharing the same team and uploaded track, and scores the flight again
            from its uploaded track or, without one, from the tracker's positions in its tracking window. All current
            scores are discarded. If there are no positions, nothing is changed. The field holds the flight's current
            starting-point time: keep it to score the flight again with its own take-off, tracker start and finish times;
            a changed time moves them.
          </p>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3">
            <input
              type="datetime-local"
              aria-label="Starting-point time"
              step={1}
              className="input input-bordered input-sm w-full"
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
            <p className="text-xs text-gray-500">Time is in your browser's local time zone.</p>
            {error && <p className="text-error text-sm">{error}</p>}
            <div className="modal-action">
              <button type="submit" className="btn btn-primary btn-sm" disabled={!value || busy}>
                {busy ? 'Recalculating...' : 'Recalculate'}
              </button>
            </div>
          </form>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button>close</button>
        </form>
      </dialog>
    );
  }
);

RecalculateStartTimeModal.displayName = 'RecalculateStartTimeModal';

export default RecalculateStartTimeModal;
