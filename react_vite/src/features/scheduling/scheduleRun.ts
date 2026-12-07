import type { PendingRun } from './ScheduleConfirmDialog';

/** Sends the scheduling form to the server (the API call, or a stand-in in a test). */
export type ScheduleCall = (payload: any) => Promise<any>;

export type CheckedRun = { pending: PendingRun; result?: undefined } | { result: any; pending?: undefined };

/**
 * A run is made in two steps. The server first works out what the run would do, without writing anything (dry_run). A run that
 * deletes or moves flights is then handed back to be confirmed (pending); one that only creates flights, or changes nothing,
 * is made at once. The real run always carries the fingerprint of the plan that was checked, which the server refuses when what
 * it would delete is no longer what was shown.
 */
export const checkThenRun = async (call: ScheduleCall, formData: any): Promise<CheckedRun> => {
    const preview = await call({ ...formData, dry_run: true });
    const plan = preview.plan;
    if (plan?.needs_confirmation) {
        return { pending: { formData, plan, notes: preview.notes ?? [], warnings: preview.warnings ?? [] } };
    }
    return { result: await call({ ...formData, fingerprint: plan?.fingerprint }) };
};

/** Makes the run the organiser has confirmed. */
export const confirmRun = (call: ScheduleCall, pending: PendingRun): Promise<any> =>
    call({ ...pending.formData, fingerprint: pending.plan.fingerprint });

/** A time of the plan as the organiser reads it: in the task's time zone, with seconds when [withSeconds]. */
export const formatPlanTime = (value: string, timeZone: string, withSeconds = false): string =>
    new Date(value).toLocaleString([], {
        timeZone,
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        ...(withSeconds ? { second: '2-digit' as const } : {}),
    });

/** Whether a time of the plan is not on a whole minute (a change is then shown to the second, both times). */
export const hasSeconds = (value: string): boolean => new Date(value).getUTCSeconds() !== 0;
