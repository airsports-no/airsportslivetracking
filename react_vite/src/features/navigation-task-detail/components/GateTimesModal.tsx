import React, { forwardRef, useImperativeHandle, useRef, useState } from 'react';
import {
  AdministrativePenaltyCategory,
  applyQuarantinePenalty,
  fetchGateTimes,
  GateTimesResponse,
  removeScoreLogEntry,
} from '../api';
import { formatTimeInZone } from '../utils';
import { describeQualityLogEntry, isQualityTask, penaltyConsequence, PenaltyMode, rawPointsLegend } from '../../../utils/taskScore';

export interface GateTimesModalHandle {
  open: () => void;
}

interface GateTimesModalProps {
  contestId: number;
  navigationTaskId: number;
  contestantId: number;
  contestantNumber: number;
  canManage: boolean;
  timeZone: string;
  onChanged: () => void;
}

const DEFAULT_CATEGORY = 'quarantine';

const GateTimesModal = forwardRef<GateTimesModalHandle, GateTimesModalProps>(
  ({ contestId, navigationTaskId, contestantId, contestantNumber, canManage, timeZone, onChanged }, ref) => {
    const dialogRef = useRef<HTMLDialogElement>(null);
    const [data, setData] = useState<GateTimesResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // A failed action stays until the next action starts or the modal is opened again: reloading the list does not clear it
    const [actionError, setActionError] = useState<string | null>(null);
    const [busyEntryPk, setBusyEntryPk] = useState<number | null>(null);

    const [category, setCategory] = useState(DEFAULT_CATEGORY);
    const [points, setPoints] = useState('100');
    // A quality task takes a penalty off the raw quality score, or a percentage off the final task score
    const [mode, setMode] = useState<PenaltyMode>('percentage');
    const [percentage, setPercentage] = useState('100');
    const [reason, setReason] = useState('');
    const [applyingPenalty, setApplyingPenalty] = useState(false);

    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await fetchGateTimes(contestId, navigationTaskId, contestantId);
        setData(response);
      } catch (err: any) {
        setError(err.message || 'Failed to load gate times');
      } finally {
        setLoading(false);
      }
    };

    useImperativeHandle(ref, () => ({
      open: () => {
        dialogRef.current?.showModal();
        setActionError(null);
        load();
      },
    }));

    const handleRemoveEntry = async (entryPk: number) => {
      if (busyEntryPk !== null || !window.confirm('Remove this score log entry?')) return;
      setBusyEntryPk(entryPk);
      setActionError(null);
      try {
        await removeScoreLogEntry(contestId, navigationTaskId, contestantId, entryPk);
        await load();
        onChanged();
      } catch (err: any) {
        setActionError(err.message || 'Failed to remove score log entry');
      } finally {
        setBusyEntryPk(null);
      }
    };

    const handleApplyPenalty = async (event: React.FormEvent) => {
      event.preventDefault();
      const percentageMode = isQualityTask(data) && mode === 'percentage';
      const pointsValue = Number(percentageMode ? percentage : points);
      if (Number.isNaN(pointsValue) || (percentageMode && (pointsValue < 0 || pointsValue > 100))) return;
      setApplyingPenalty(true);
      setActionError(null);
      try {
        await applyQuarantinePenalty(
          contestId,
          navigationTaskId,
          contestantId,
          percentageMode ? { points: 0, percentage: pointsValue, reason, category } : { points: pointsValue, reason, category },
        );
        setReason('');
        await load();
        onChanged();
      } catch (err: any) {
        setActionError(err.message || 'Failed to apply penalty');
      } finally {
        setApplyingPenalty(false);
      }
    };

    const quality = isQualityTask(data);
    // A quality task's entry is raw quality points or a percentage of the task score, not points of the task score
    // A measure's text (V, S) comes from the backend already worded and has no leading "points"
    const entryText = (entry: { text: string; points?: number; score_kind?: string; score_type?: string }) =>
      quality && entry.points !== undefined && !(entry.score_type && data?.score_measures?.[entry.score_type])
        ? `${describeQualityLogEntry({ points: entry.points, score_kind: entry.score_kind }).text} ${entry.text.replace(/^\S+ points /, '')}`
        : entry.text;
    const numericValue = Number(mode === 'percentage' ? percentage : points);

    const categories: [string, AdministrativePenaltyCategory][] = data
      ? Object.entries(data.administrative_penalty_categories)
      : [];

    return (
      <dialog ref={dialogRef} className="modal">
        <div className="modal-box max-w-3xl">
          <form method="dialog">
            <button
              type="button"
              className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2"
              onClick={() => dialogRef.current?.close()}
            >
              ✕
            </button>
          </form>
          <h3 className="font-bold text-lg">Gate times &amp; penalties - contestant #{contestantNumber}</h3>

          {loading && <p className="py-4 text-sm text-gray-500">Loading...</p>}
          {error && <p role="alert" className="py-4 text-error text-sm">{error}</p>}
          {actionError && <p role="alert" className="py-4 text-error text-sm">{actionError}</p>}

          {data && !loading && (
            <div className="py-2">
              <p className="text-sm text-gray-500 mb-3">
                Total distance: {data.total_distance.toFixed(1)} NM
              </p>
              {quality && <p className="text-xs text-gray-500 mb-3">{rawPointsLegend(data)}</p>}
              <div className="overflow-x-auto">
                <table className="table table-xs w-full">
                  <thead>
                    <tr>
                      <th>Gate</th>
                      <th>Distance</th>
                      <th>Planned time</th>
                      <th>Actual time</th>
                      <th>Score log</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rendered_waypoints.map((gate, index) => (
                      <tr key={gate}>
                        <td className="font-medium whitespace-nowrap">{gate}</td>
                        <td className="whitespace-nowrap">
                          {index === 0 ? '-' : data.distances[gate]?.toFixed(1) ?? '-'}
                        </td>
                        <td className="whitespace-nowrap">
                          {data.planned_times[gate] ? formatTimeInZone(data.planned_times[gate], timeZone) : '-'}
                        </td>
                        <td className="whitespace-nowrap">
                          {data.actual_times[gate] ? formatTimeInZone(data.actual_times[gate], timeZone) : '-'}
                        </td>
                        <td>
                          {(data.log[gate] || []).map((entry) => (
                            <div key={entry.pk} className="flex items-center gap-2 text-xs mb-1 last:mb-0">
                              <span>{entryText(entry)}</span>
                              {canManage && (
                                <button
                                  type="button"
                                  disabled={busyEntryPk === entry.pk}
                                  onClick={() => handleRemoveEntry(entry.pk)}
                                  className="btn btn-ghost btn-xs text-error px-1"
                                >
                                  Remove
                                </button>
                              )}
                            </div>
                          ))}
                        </td>
                      </tr>
                    ))}
                    {Object.keys(data.log)
                      .filter((gate) => !data.rendered_waypoints.includes(gate))
                      .map((gate) => (
                        <tr key={gate}>
                          <td className="font-medium whitespace-nowrap">{gate}</td>
                          <td>-</td>
                          <td>-</td>
                          <td>-</td>
                          <td>
                            {data.log[gate].map((entry) => (
                              <div key={entry.pk} className="flex items-center gap-2 text-xs mb-1 last:mb-0">
                                <span>{entryText(entry)}</span>
                                {canManage && (
                                  <button
                                    type="button"
                                    disabled={busyEntryPk === entry.pk}
                                    onClick={() => handleRemoveEntry(entry.pk)}
                                    className="btn btn-ghost btn-xs text-error px-1"
                                  >
                                    Remove
                                  </button>
                                )}
                              </div>
                            ))}
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>

              {canManage && data.can_apply_quarantine_penalty && categories.length > 0 && (
                <form onSubmit={handleApplyPenalty} className="mt-4 border-t border-base-200 pt-4 flex flex-wrap items-end gap-2">
                  <div className="form-control">
                    <label className="label label-text text-xs">Category</label>
                    <select
                      className="select select-bordered select-sm"
                      value={category}
                      onChange={(e) => setCategory(e.target.value)}
                    >
                      {categories.map(([key, config]) => (
                        <option key={key} value={key}>
                          {config.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {quality && (
                    <div className="form-control">
                      <label className="label label-text text-xs">Penalty is</label>
                      <select
                        className="select select-bordered select-sm"
                        value={mode}
                        onChange={(e) => setMode(e.target.value as PenaltyMode)}
                      >
                        <option value="percentage">A percentage of the task score</option>
                        <option value="points">Raw points off the quality score</option>
                      </select>
                    </div>
                  )}
                  <div className="form-control">
                    <label className="label label-text text-xs">
                      {quality ? (mode === 'percentage' ? 'Percent (100 = quarantine breach)' : 'Raw points to deduct') : 'Points'}
                    </label>
                    {quality && mode === 'percentage' ? (
                      <input
                        type="number"
                        min={0}
                        max={100}
                        className="input input-bordered input-sm w-24"
                        value={percentage}
                        onChange={(e) => setPercentage(e.target.value)}
                      />
                    ) : (
                      <input
                        type="number"
                        className="input input-bordered input-sm w-24"
                        value={points}
                        onChange={(e) => setPoints(e.target.value)}
                      />
                    )}
                  </div>
                  <div className="form-control flex-1 min-w-[160px]">
                    <label className="label label-text text-xs">Reason</label>
                    <input
                      type="text"
                      className="input input-bordered input-sm w-full"
                      placeholder={categories.find(([key]) => key === category)?.[1].default_reason}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  </div>
                  <button type="submit" className="btn btn-primary btn-sm" disabled={applyingPenalty}>
                    {applyingPenalty ? 'Applying...' : 'Apply penalty'}
                  </button>
                  {quality && (
                    <p className="basis-full text-xs text-gray-500" data-testid="penalty-consequence">
                      {penaltyConsequence(data, mode, numericValue)} {mode === 'points' ? 'A positive number reduces the score.' : ''}
                    </p>
                  )}
                </form>
              )}
            </div>
          )}
        </div>
        <form method="dialog" className="modal-backdrop">
          <button>close</button>
        </form>
      </dialog>
    );
  }
);

GateTimesModal.displayName = 'GateTimesModal';

export default GateTimesModal;
