// What the timeline shows and checks, as plain functions (the component only hands them to vis-timeline), so that it can be
// tested without a browser. Every time is read in the contest's zone.

import { hasFlown } from './flightProtection';
import { formatInZone, roundToMinute, zoneAbbreviation } from './timeZone';

const MINUTE_MS = 60000;

/**
 * Where a flight's bar ends. Adaptive-start flights use their scheduled finish (their real take-off is not fixed either, so
 * a real landing is not a like-for-like comparison with everybody else's schedule); everybody else uses the real landing
 * time once it is known, and the finished-by time before that. Shared by the overtake test and the bar itself.
 */
export function getBlockEndTime(contestant: any): number {
    if (contestant.adaptive_start) {
        return new Date(contestant.finished_by_time).getTime();
    }
    return contestant.landing_time
        ? new Date(contestant.landing_time).getTime()
        : new Date(contestant.finished_by_time).getTime();
}

/** Where a flight's bar starts: the take-off, or for an adaptive start the moment tracking opens. */
export const getBlockStartTime = (contestant: any): number =>
    new Date(contestant.adaptive_start ? contestant.tracker_start_time : contestant.takeoff_time).getTime();

const personName = (person: any): string => (person ? `${person.first_name ?? ''} ${person.last_name ?? ''}`.trim() : '');

/** What is written on the bar: the number and a short name. Everything else is in the tooltip. */
export const barLabel = (contestant: any): string => {
    const pilot = contestant?.team?.crew?.member1;
    const short = pilot?.last_name || pilot?.first_name || '';
    return `#${contestant.contestant_number}${short ? ` ${short}` : ''}`;
};

export const trackerDescription = (contestant: any): string => {
    switch (contestant?.tracking_device) {
        case 'device':
            return contestant.tracker_device_id ? `Tracker ${contestant.tracker_device_id}` : 'Tracker';
        case 'pilot_app':
            return "Pilot's app";
        case 'copilot_app':
            return "Co-pilot's app";
        case 'pilot_app_or_copilot_app':
            return "App (pilot's or co-pilot's)";
        default:
            return '';
    }
};

/** The tooltip of a bar: the whole crew, the aircraft, the times of the flight, and what is special about it. */
export const barTooltip = (contestant: any, zone: string, extraLines: string[] = []): string => {
    const team = contestant.team ?? {};
    const crew = [personName(team.crew?.member1), personName(team.crew?.member2)].filter(Boolean).join(' / ');
    const aeroplane = team.aeroplane?.registration
        ? `${team.aeroplane.registration}${team.aeroplane.type ? ` (${team.aeroplane.type})` : ''}`
        : '';
    const at = (value: string) => formatInZone(value, zone, 'time');
    const lines = [
        `#${contestant.contestant_number} ${crew}`.trim(),
        aeroplane,
        contestant.adaptive_start
            ? `Adaptive start: no fixed take-off, tracked ${at(contestant.tracker_start_time)} to ${at(contestant.finished_by_time)}`
            : `Take-off ${at(contestant.takeoff_time)}, tracked ${at(contestant.tracker_start_time)} to ${at(contestant.finished_by_time)}`,
        contestant.landing_time && !contestant.adaptive_start ? `Landing ${at(contestant.landing_time)}` : '',
        contestant.air_speed ? `Airspeed ${contestant.air_speed} kt` : '',
        trackerDescription(contestant),
        `Times in ${zoneAbbreviation(contestant.takeoff_time, zone)} (${zone})`,
        ...extraLines,
    ];
    return lines.filter(Boolean).join('\n');
};

/** Rows of the timeline: one per aircraft, in the order of their first flight. */
export const aircraftOrder = (contestants: any[]): { id: string; minTime: number }[] => {
    const rows = new Map<string, number>();
    for (const contestant of contestants) {
        const registration = contestant.team?.aeroplane?.registration || 'Unknown';
        const start = getBlockStartTime(contestant);
        if (!rows.has(registration) || start < (rows.get(registration) as number)) rows.set(registration, start);
    }
    return Array.from(rows, ([id, minTime]) => ({ id, minTime })).sort((a, b) => a.minTime - b.minTime);
};

export interface MovedTimes {
    tracker_start_time: string;
    takeoff_time: string;
    finished_by_time: string;
}

export interface Move {
    /** The times to save. */
    to: MovedTimes;
    /** The times the flight had: what Undo restores. */
    from: MovedTimes;
    /** The minute the bar's start was dropped on, as the instant. */
    startMs: number;
}

const timesOf = (contestant: any): MovedTimes => ({
    tracker_start_time: new Date(contestant.tracker_start_time).toISOString(),
    takeoff_time: new Date(contestant.takeoff_time).toISOString(),
    finished_by_time: new Date(contestant.finished_by_time).toISOString(),
});

/**
 * The move of a bar that was dropped with its start at `droppedStartMs`. The start snaps to a whole minute, and the three
 * times of the flight move by the same amount, so that what the bar shows is what is saved. null when the flight stays
 * where it was (no save, no undo).
 */
export const planMove = (contestant: any, droppedStartMs: number): Move | null => {
    const startMs = roundToMinute(droppedStartMs);
    const delta = startMs - getBlockStartTime(contestant);
    if (delta === 0) return null;
    const shift = (value: string) => new Date(new Date(value).getTime() + delta).toISOString();
    return {
        startMs,
        from: timesOf(contestant),
        to: {
            tracker_start_time: shift(contestant.tracker_start_time),
            takeoff_time: shift(contestant.takeoff_time),
            finished_by_time: shift(contestant.finished_by_time),
        },
    };
};

/**
 * What to warn about when a flight was moved by hand, without blocking it: before the current time, or outside the
 * task's window. (The scheduler's own rules - intervals, overtaking, aircraft, crew and tracker switch times - are tested by
 * the server: see check_flight_rules.)
 */
export const moveWarnings = (
    contestant: any,
    to: MovedTimes,
    task: { start_time: string; finish_time: string },
    now: Date,
    zone: string,
): string[] => {
    const label = barLabel(contestant);
    const at = (iso: string) => formatInZone(iso, zone, 'datetime');
    const warnings: string[] = [];
    const takeoff = new Date(to.takeoff_time).getTime();
    const trackerStart = new Date(to.tracker_start_time).getTime();
    const finish = new Date(to.finished_by_time).getTime();
    const windowStart = new Date(task.start_time).getTime();
    const windowFinish = new Date(task.finish_time).getTime();
    const adaptive = Boolean(contestant.adaptive_start);

    if (!adaptive && takeoff < now.getTime()) {
        warnings.push(`${label} now takes off at ${at(to.takeoff_time)}, which is in the past (it is ${formatInZone(now, zone, 'datetime')}).`);
    } else if (adaptive && trackerStart < now.getTime()) {
        warnings.push(`${label} is now tracked from ${at(to.tracker_start_time)}, which is in the past.`);
    }
    if (trackerStart < windowStart) {
        warnings.push(`${label} is now tracked from ${at(to.tracker_start_time)}, before the task's window opens (${at(task.start_time)}).`);
    }
    if (finish > windowFinish) {
        warnings.push(`${label} is now tracked until ${at(to.finished_by_time)}, after the task's window closes (${at(task.finish_time)}).`);
    }
    return warnings;
};

/** The flights, earliest first, as the keyboard steps through them. */
export const flightsInTimeOrder = (contestants: any[]): any[] =>
    [...contestants].sort((a, b) => getBlockStartTime(a) - getBlockStartTime(b) || a.id - b.id);

/** The flight after (step 1) or before (step -1) `currentId` in time order; the first or last when none is selected. */
export const stepSelection = (contestants: any[], currentId: number | null, step: 1 | -1): number | null => {
    const ordered = flightsInTimeOrder(contestants);
    if (ordered.length === 0) return null;
    const index = ordered.findIndex((c) => c.id === currentId);
    if (index === -1) return (step === 1 ? ordered[0] : ordered[ordered.length - 1]).id;
    const next = Math.min(Math.max(index + step, 0), ordered.length - 1);
    return ordered[next].id;
};

/** Whether the lock can be toggled and the flight removed on the timeline. */
export const flightActions = (contestant: any | null): { canLock: boolean; canDelete: boolean; locked: boolean; why: string } => {
    if (!contestant) return { canLock: false, canDelete: false, locked: false, why: 'Select a flight first.' };
    if (hasFlown(contestant)) {
        return { canLock: false, canDelete: false, locked: true, why: 'Tracking has started: the flight cannot be changed or removed here.' };
    }
    const locked = Boolean(contestant.schedule_locked);
    return {
        canLock: true,
        canDelete: !locked,
        locked,
        why: locked ? 'Unlock the flight to move or remove it.' : '',
    };
};

export { MINUTE_MS };
