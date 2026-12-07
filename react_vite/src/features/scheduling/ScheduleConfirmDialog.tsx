import React, { useEffect, useRef } from 'react';
import { formatPlanTime, hasSeconds, offsetsDiffer } from './scheduleRun';

/** What a run would do, as the server's preview (a dry run) returns it. */
export interface SchedulePlan {
    deletions: { contestant: number; label: string; contestant_number: number; takeoff_time: string; reason: string; reason_text: string }[];
    retimed: { contestant: number; label: string; contestant_number: number; old_takeoff_time: string; new_takeoff_time: string }[];
    created: { contest_team: number; label: string; new_takeoff_time: string }[];
    kept_self_booked: { contestant: number; label: string; takeoff_time: string }[];
    kept_flown?: { contestant: number; label: string; takeoff_time: string }[];
    fingerprint: string;
    needs_confirmation: boolean;
}

export interface PendingRun {
    formData: any;
    plan: SchedulePlan;
    notes: string[];
    warnings: string[];
}

interface ScheduleConfirmDialogProps {
    pending: PendingRun | null;
    timeZone: string;
    busy?: boolean;
    onConfirm: () => void;
    onCancel: () => void;
}

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

/**
 * Shown before a run that deletes or moves flights: what will be deleted first and prominently, then what moves, what is new,
 * and what the run leaves alone. Nothing has been written when this is open.
 */
const ScheduleConfirmDialog: React.FC<ScheduleConfirmDialogProps> = ({ pending, timeZone, busy, onConfirm, onCancel }) => {
    const dialogRef = useRef<HTMLDialogElement>(null);

    useEffect(() => {
        const dialog = dialogRef.current;
        if (!dialog) return;
        if (pending && !dialog.open) dialog.showModal();
        if (!pending && dialog.open) dialog.close();
    }, [pending]);

    const plan = pending?.plan;
    const deletions = plan?.deletions ?? [];
    const retimed = plan?.retimed ?? [];
    const created = plan?.created ?? [];
    const kept = plan?.kept_self_booked ?? [];
    const flown = plan?.kept_flown ?? [];
    const warnings = pending?.warnings ?? [];

    return (
        <dialog
            ref={dialogRef}
            className="modal"
            aria-labelledby="schedule-confirm-title"
            onCancel={event => {
                // Escape: not while the run is being made (the buttons are disabled then too), or the dialog would close on a
                // run that goes on and apply its changes after the organiser believes it was cancelled
                if (busy) {
                    event.preventDefault();
                    return;
                }
                onCancel();
            }}
            data-testid="schedule-confirm"
        >
            <div className="modal-box max-w-2xl">
                <h3 id="schedule-confirm-title" className="font-bold text-lg">Check what this run does</h3>
                <p className="text-sm opacity-70">Nothing has been changed yet. Times are in {timeZone}.</p>

                {deletions.length > 0 && (
                    <div className="alert alert-error mt-4 items-start" role="alert" data-testid="schedule-confirm-deletions">
                        <div className="w-full">
                            <h4 className="font-bold">
                                {plural(deletions.length, 'flight will be DELETED', 'flights will be DELETED')}
                            </h4>
                            <ul className="mt-1 text-sm space-y-1 max-h-48 overflow-y-auto">
                                {deletions.map(item => (
                                    <li key={item.contestant}>
                                        <strong>#{item.contestant_number} {item.label}</strong>, {formatPlanTime(item.takeoff_time, timeZone)}
                                        {' '}&ndash; {item.reason_text}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    </div>
                )}

                {retimed.length > 0 && (
                    <div className="mt-4" data-testid="schedule-confirm-retimed">
                        <h4 className="font-bold">{plural(retimed.length, 'flight gets a new take-off time', 'flights get new take-off times')}</h4>
                        <p className="text-xs opacity-70">The flight orders made for the old times are removed. Tell your pilots and send the flight orders again from the task page.</p>
                        <ul className="mt-1 text-sm space-y-1 max-h-48 overflow-y-auto">
                            {retimed.map(item => {
                                // 10:00:50 -> 10:00:00 must not read 10:00 -> 10:00
                                const seconds = hasSeconds(item.old_takeoff_time) || hasSeconds(item.new_takeoff_time);
                                // 02:30 -> 02:30 on the night the clocks go back: say which one
                                const offset = offsetsDiffer(item.old_takeoff_time, item.new_takeoff_time, timeZone);
                                return (
                                    <li key={item.contestant}>
                                        #{item.contestant_number} {item.label}: {formatPlanTime(item.old_takeoff_time, timeZone, seconds, offset)}
                                        {' '}&rarr; <strong>{formatPlanTime(item.new_takeoff_time, timeZone, seconds, offset)}</strong>
                                    </li>
                                );
                            })}
                        </ul>
                    </div>
                )}

                {created.length > 0 && (
                    <div className="mt-4" data-testid="schedule-confirm-created">
                        <h4 className="font-bold">{plural(created.length, 'new flight', 'new flights')}</h4>
                        <ul className="mt-1 text-sm space-y-1 max-h-32 overflow-y-auto">
                            {created.map(item => (
                                <li key={item.contest_team}>
                                    {item.label}: {formatPlanTime(item.new_takeoff_time, timeZone)}
                                </li>
                            ))}
                        </ul>
                    </div>
                )}

                {kept.length > 0 && (
                    <p className="mt-4 text-sm" data-testid="schedule-confirm-kept">
                        {plural(kept.length, 'flight booked by a pilot is', 'flights booked by pilots are')} kept as they are and
                        count as fixed flights: {kept.map(item => `${item.label} ${formatPlanTime(item.takeoff_time, timeZone)}`).join('; ')}.
                    </p>
                )}

                {flown.length > 0 && (
                    <p className="mt-4 text-sm" data-testid="schedule-confirm-flown">
                        {plural(flown.length, 'flight has', 'flights have')} started or {flown.length === 1 ? 'has' : 'have'} a track or a
                        score and {flown.length === 1 ? 'is' : 'are'} never moved or deleted by a run:{' '}
                        {flown.map(item => `${item.label} ${formatPlanTime(item.takeoff_time, timeZone)}`).join('; ')}.
                    </p>
                )}

                {warnings.length > 0 && (
                    <div className="alert alert-warning mt-4 items-start text-sm" role="status">
                        <ul className="space-y-1">
                            {warnings.map((warning, index) => (
                                <li key={index}>{warning}</li>
                            ))}
                        </ul>
                    </div>
                )}

                <div className="modal-action">
                    <button type="button" className="btn" onClick={onCancel} disabled={busy}>
                        Cancel
                    </button>
                    <button
                        type="button"
                        className={`btn ${deletions.length > 0 ? 'btn-error' : 'btn-primary'}`}
                        onClick={onConfirm}
                        disabled={busy}
                    >
                        {busy
                            ? <span className="loading loading-spinner"></span>
                            : deletions.length > 0
                              ? `Delete ${plural(deletions.length, 'flight', 'flights')} and schedule`
                              : 'Schedule'}
                    </button>
                </div>
            </div>
        </dialog>
    );
};

export default ScheduleConfirmDialog;
