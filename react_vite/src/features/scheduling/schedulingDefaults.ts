// Pure helpers for the scheduling form's starting values and team selection, kept out of the component so they
// can be tested and so the form decides them once per page visit instead of on every render.

const MINUTE_MS = 60000;

const ceilToMinute = (date: Date): Date => new Date(Math.ceil(date.getTime() / MINUTE_MS) * MINUTE_MS);

/** The task's own first take-off: its start time plus the planning time. */
export const taskFirstTakeoff = (navigationTask: any): Date => {
    const start = new Date(navigationTask.start_time);
    return new Date(start.getTime() + (navigationTask.planning_time ?? 0) * MINUTE_MS);
};

/** Reschedule From: what the last successful run used, otherwise the task's own first take-off. */
export const defaultRescheduleFrom = (navigationTask: any): Date =>
    navigationTask.schedule_start_time ? new Date(navigationTask.schedule_start_time) : taskFirstTakeoff(navigationTask);

/**
 * Takeoff Time (the first flight the scheduler places). A task that has not started yet begins at its own first
 * take-off. A task that is under way cannot place a flight in the past: the earliest is now plus the planning time.
 * Never earlier than Reschedule From, which the server refuses.
 */
export const defaultTakeoffTime = (navigationTask: any, rescheduleFrom: Date, now: Date): Date => {
    const firstTakeoff = taskFirstTakeoff(navigationTask);
    if (now.getTime() < firstTakeoff.getTime()) {
        return new Date(Math.max(firstTakeoff.getTime(), rescheduleFrom.getTime()));
    }
    const earliest = ceilToMinute(new Date(now.getTime() + (navigationTask.planning_time ?? 0) * MINUTE_MS));
    return new Date(Math.max(rescheduleFrom.getTime(), earliest.getTime()));
};

export interface TeamSelection {
    selected: number[];
    /** Teams that already had a flight when we last looked: only teams not in here are "newly appearing". */
    known: number[];
}

/**
 * The ticked teams. The first call (previous === null) ticks every team that already has a flight in the task. After
 * that the organiser's own ticks and unticks stay as they are (a lock toggle or a drag replaces the contestant list
 * but must not reset them); only teams that newly get a flight are added.
 */
export const mergeTeamSelection = (
    previous: TeamSelection | null,
    contestTeams: any[],
    contestants: any[],
): TeamSelection => {
    const flightTeamIds = new Set<number>(contestants.map((c) => c.team?.id).filter(Boolean));
    const teamsWithFlights = contestTeams.filter((ct) => flightTeamIds.has(ct.team?.id)).map((ct) => ct.id as number);
    if (previous === null) {
        return { selected: teamsWithFlights, known: teamsWithFlights };
    }
    const known = new Set(previous.known);
    const added = teamsWithFlights.filter((id) => !known.has(id));
    if (added.length === 0) return previous;
    return {
        selected: [...previous.selected, ...added.filter((id) => !previous.selected.includes(id))],
        known: [...previous.known, ...added],
    };
};

// A server complaint about one field can depend on another field (the lead time is compared with the tracker switch
// time; Takeoff Time with Reschedule From). Changing either makes the complaint stale.
const DEPENDENT_FIELDS: Record<string, string[]> = {
    tracker_lead_time_minutes: ['minutes_for_tracker_switch'],
    minutes_for_tracker_switch: ['tracker_lead_time_minutes'],
    first_takeoff_time: ['next_takeoff_time'],
    next_takeoff_time: ['first_takeoff_time'],
};

/** The field errors left after `changedField` was edited: its own and its dependent fields' errors are dropped. */
export const clearFieldErrors = (errors: Record<string, string>, changedField: string): Record<string, string> => {
    const stale = [changedField, ...(DEPENDENT_FIELDS[changedField] ?? [])];
    if (!stale.some((field) => field in errors)) return errors;
    return Object.fromEntries(Object.entries(errors).filter(([field]) => !stale.includes(field)));
};

/** A landing task: no route to fly and no order, so a run gives every flight the same take-off time and window. */
export const isLandingTask = (navigationTask: any): boolean => {
    // A list of types, or (older data) the one type as a string
    const taskType = navigationTask?.scorecard?.task_type;
    return (Array.isArray(taskType) || typeof taskType === 'string') && taskType.includes('landing');
};
