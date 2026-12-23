import React, { forwardRef, useImperativeHandle, useRef, useState } from 'react';
import { batchUpdateContestants } from '../api';
import { ContestantRow } from '../types';

interface BatchUpdateContestantsModalProps {
  contestId: number;
  navigationTaskId: number;
  contestants: ContestantRow[];
  onUpdated: () => void;
}

export interface BatchUpdateContestantsModalHandle {
  /** Opens the window as new: no flight ticked, the default values, and no result of an earlier batch. */
  open: () => void;
}

const DEFAULT_WIND_SPEED = '8';
const DEFAULT_WIND_DIRECTION = '0';
const DEFAULT_TIME_SHIFT = '0';

const BatchUpdateContestantsModal = forwardRef<BatchUpdateContestantsModalHandle, BatchUpdateContestantsModalProps>(
  ({ contestId, navigationTaskId, contestants, onUpdated }, ref) => {
    const dialogRef = useRef<HTMLDialogElement>(null);
    const [selected, setSelected] = useState<Set<number>>(new Set());
    const [updateWind, setUpdateWind] = useState(false);
    const [windSpeed, setWindSpeed] = useState(DEFAULT_WIND_SPEED);
    const [windDirection, setWindDirection] = useState(DEFAULT_WIND_DIRECTION);
    const [shiftTimes, setShiftTimes] = useState(false);
    const [timeShiftMinutes, setTimeShiftMinutes] = useState(DEFAULT_TIME_SHIFT);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [resultMessage, setResultMessage] = useState<string | null>(null);
    const [skipped, setSkipped] = useState<{ id: number; label: string; reason: string }[]>([]);
    const [notes, setNotes] = useState<string[]>([]);

    // Every opening is a new batch. The ticks of the last one may name flights that have since been deleted or re-timed,
    // and its result describes a change already made, so nothing of it is kept (a batch still running keeps its busy flag
    // and reports into the fresh window).
    useImperativeHandle(ref, () => ({
      open: () => {
        setSelected(new Set());
        setUpdateWind(false);
        setWindSpeed(DEFAULT_WIND_SPEED);
        setWindDirection(DEFAULT_WIND_DIRECTION);
        setShiftTimes(false);
        setTimeShiftMinutes(DEFAULT_TIME_SHIFT);
        setError(null);
        setResultMessage(null);
        setSkipped([]);
        setNotes([]);
        dialogRef.current?.showModal();
      },
    }));

    const toggle = (pk: number) => {
      setSelected((prev) => {
        const next = new Set(prev);
        if (next.has(pk)) next.delete(pk);
        else next.add(pk);
        return next;
      });
    };

    const toggleAll = () => {
      setSelected((prev) => (prev.size === contestants.length ? new Set() : new Set(contestants.map((c) => c.pk))));
    };

    const handleSubmit = async (event: React.FormEvent) => {
      event.preventDefault();
      if (selected.size === 0 || (!updateWind && !shiftTimes)) return;
      setBusy(true);
      setError(null);
      setResultMessage(null);
      setSkipped([]);
      setNotes([]);
      try {
        const result = await batchUpdateContestants(contestId, navigationTaskId, {
          contestant_ids: Array.from(selected),
          update_wind: updateWind,
          wind_speed: updateWind ? Number(windSpeed) : undefined,
          wind_direction: updateWind ? Number(windDirection) : undefined,
          shift_times: shiftTimes,
          time_shift_minutes: shiftTimes ? Number(timeShiftMinutes) : undefined,
        });
        setResultMessage(`Updated ${result.updated} of ${selected.size} selected contestant(s).`);
        setSkipped(result.skipped ?? []);
        setNotes(result.notes ?? []);
        onUpdated();
      } catch (err: any) {
        setError(err.message || 'Failed to batch-update contestants');
      } finally {
        setBusy(false);
      }
    };

    return (
      <dialog ref={dialogRef} className="modal">
        <div className="modal-box max-w-lg">
          <form method="dialog">
            <button
              type="button"
              className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2"
              onClick={() => dialogRef.current?.close()}
            >
              ✕
            </button>
          </form>
          <h3 className="font-bold text-lg mb-2">Batch update contestants</h3>
          <p className="text-xs text-gray-500 mb-2">
            Flights that have started (or have a track or a score) or whose calculator is running are skipped and listed
            below. The finish of a flight is worked out again when its wind changes. If one flight cannot take the change,
            none is changed.
          </p>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3">
            <div className="max-h-40 overflow-y-auto border border-base-300 rounded p-2 flex flex-col">
              <label className="label cursor-pointer justify-start gap-2 text-xs font-semibold w-full">
                <input type="checkbox" className="checkbox checkbox-xs" checked={selected.size === contestants.length && contestants.length > 0} onChange={toggleAll} />
                <span>Select all</span>
              </label>
              {contestants.map((contestant) => (
                <label key={contestant.pk} className="label cursor-pointer justify-start gap-2 text-xs w-full">
                  <input
                    type="checkbox"
                    className="checkbox checkbox-xs"
                    checked={selected.has(contestant.pk)}
                    onChange={() => toggle(contestant.pk)}
                  />
                  <span>
                    #{contestant.contestant_number} {contestant.team.crew.member1.first_name} {contestant.team.crew.member1.last_name}
                  </span>
                </label>
              ))}
            </div>

            <div className="border-t border-base-200 pt-2">
              <label className="label cursor-pointer justify-start gap-2">
                <input type="checkbox" className="checkbox checkbox-sm" checked={updateWind} onChange={(e) => setUpdateWind(e.target.checked)} />
                <span className="label-text">Update wind speed/direction</span>
              </label>
              {updateWind && (
                <div className="flex gap-2 ml-6">
                  <label className="form-control">
                    <span className="label-text text-xs">Wind speed (knots)</span>
                    <input
                      type="number"
                      className="input input-bordered input-sm w-28"
                      placeholder="e.g. 8"
                      value={windSpeed}
                      onChange={(e) => setWindSpeed(e.target.value)}
                    />
                  </label>
                  <label className="form-control">
                    <span className="label-text text-xs">Wind direction (0-360°, from)</span>
                    <input
                      type="number"
                      className="input input-bordered input-sm w-28"
                      placeholder="e.g. 270"
                      value={windDirection}
                      onChange={(e) => setWindDirection(e.target.value)}
                    />
                  </label>
                </div>
              )}
            </div>

            <div>
              <label className="label cursor-pointer justify-start gap-2">
                <input type="checkbox" className="checkbox checkbox-sm" checked={shiftTimes} onChange={(e) => setShiftTimes(e.target.checked)} />
                <span className="label-text">Shift contestant times</span>
              </label>
              {shiftTimes && (
                <div className="ml-6">
                  <label className="form-control">
                    <span className="label-text text-xs">Time shift (minutes, negative = earlier)</span>
                    <input
                      type="number"
                      className="input input-bordered input-sm w-48"
                      placeholder="e.g. 15 or -15"
                      value={timeShiftMinutes}
                      onChange={(e) => setTimeShiftMinutes(e.target.value)}
                    />
                  </label>
                </div>
              )}
            </div>

            {resultMessage && <p className="text-success text-sm">{resultMessage}</p>}
            {notes.length > 0 && (
              <div className="text-warning text-sm" data-testid="batch-notes">
                {notes.map((note) => (
                  <p key={note}>{note}</p>
                ))}
              </div>
            )}
            {skipped.length > 0 && (
              <div className="text-warning text-sm" data-testid="batch-skipped">
                <p className="font-semibold">Skipped, not changed:</p>
                <ul className="list-disc list-inside">
                  {skipped.map((item) => (
                    <li key={item.id}>
                      {item.label}: {item.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {error && <p className="text-error text-sm">{error}</p>}
            <div className="modal-action">
              <button type="submit" className="btn btn-primary btn-sm" disabled={selected.size === 0 || (!updateWind && !shiftTimes) || busy}>
                {busy ? 'Updating...' : `Update ${selected.size} contestant(s)`}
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

BatchUpdateContestantsModal.displayName = 'BatchUpdateContestantsModal';

export default BatchUpdateContestantsModal;
