// The start list of a task: the rows the timetable shows, the page prints and the CSV file holds, all made from the same
// function so that they cannot disagree. Times are read in the contest's zone.

import { trackerDescription } from './timelineModel';
import { formatInZone, zoneLabel } from './timeZone';

export interface StartListRow {
    id: number;
    number: number;
    /** YYYY-MM-DD of the take-off (of the start of tracking for an adaptive start), in the contest's zone. */
    date: string;
    pilot: string;
    navigator: string;
    registration: string;
    aircraftType: string;
    tracker: string;
    adaptive: boolean;
    /** HH:mm, empty where there is none (an adaptive start has no planning time and no take-off). */
    planning: string;
    takeoff: string;
    startPoint: string;
    landing: string;
    trackingFrom: string;
    airSpeed: string;
    /** The take-off as an instant with its offset (for an adaptive start: when tracking opens). */
    iso: string;
    /** The last time the row shows (the landing), as an instant: its offset can differ from the take-off's when the clocks change. */
    endIso: string;
    /** The first time the row shows (the planning time, or when tracking opens), as an instant. */
    firstIso: string;
    overlapWarnings: boolean;
}

export interface StartList {
    rows: StartListRow[];
    /** The flights are on more than one day: the date is shown in a column. */
    multiDay: boolean;
    hasAdaptive: boolean;
}

const personName = (person: any): string => (person ? `${person.first_name ?? ''} ${person.last_name ?? ''}`.trim() : '');

/** When the flight is at the starting point: the planned gate time, or the take-off plus the minutes to the starting point. */
const startPointTime = (contestant: any, navigationTask: any): string => {
    const waypoints = navigationTask.route?.waypoints;
    if (contestant.gate_times && waypoints?.length > 0) {
        const planned = contestant.gate_times[waypoints[0].name];
        if (planned) return planned;
    }
    const takeoff = new Date(contestant.takeoff_time).getTime();
    return new Date(takeoff + (contestant.minutes_to_starting_point || 0) * 60000).toISOString();
};

export const buildStartList = (navigationTask: any, zone: string): StartList => {
    const contestants: any[] = [...(navigationTask?.contestant_set ?? [])].sort(
        (a, b) => new Date(a.takeoff_time).getTime() - new Date(b.takeoff_time).getTime() || a.id - b.id,
    );
    const planningMinutes = navigationTask?.planning_time ?? 45;
    const at = (value: string | number | Date | null | undefined) => formatInZone(value, zone, 'time');
    const rows = contestants.map((c): StartListRow => {
        const adaptive = Boolean(c.adaptive_start);
        const reference = adaptive ? c.tracker_start_time : c.takeoff_time;
        const takeoffMs = new Date(c.takeoff_time).getTime();
        return {
            id: c.id,
            number: c.contestant_number,
            date: formatInZone(reference, zone, 'date'),
            pilot: personName(c.team?.crew?.member1),
            navigator: personName(c.team?.crew?.member2),
            registration: c.team?.aeroplane?.registration ?? '',
            aircraftType: c.team?.aeroplane?.type ?? '',
            tracker: trackerDescription(c),
            adaptive,
            planning: adaptive ? '' : at(takeoffMs - planningMinutes * 60000),
            takeoff: adaptive ? '' : at(c.takeoff_time),
            startPoint: adaptive ? 'Adaptive' : at(startPointTime(c, navigationTask)),
            landing: at(c.landing_time_after_final_gate || c.finished_by_time),
            trackingFrom: at(c.tracker_start_time),
            airSpeed: c.air_speed ? String(c.air_speed) : '',
            iso: formatInZone(reference, zone, 'iso'),
            firstIso: formatInZone(
                Math.min(
                    ...[adaptive ? NaN : takeoffMs - planningMinutes * 60000, new Date(c.tracker_start_time).getTime(), new Date(reference).getTime()].filter(
                        (ms) => !Number.isNaN(ms),
                    ),
                ),
                zone,
                'iso',
            ),
            endIso: formatInZone(c.landing_time_after_final_gate || c.finished_by_time || reference, zone, 'iso'),
            overlapWarnings: Boolean(c.overlap_warnings && c.overlap_warnings.length > 0),
        };
    });
    return {
        rows,
        multiDay: new Set(rows.map((row) => row.date)).size > 1,
        hasAdaptive: rows.some((row) => row.adaptive),
    };
};

/** What the page and the printout say at the top: the contest, the task, the date or dates, and the zone. */
export const startListHeading = (navigationTask: any, zone: string, rows: StartListRow[]) => {
    // Chronological, not in row order: an adaptive flight can show an earlier date than the flight before it
    const dates = Array.from(new Set(rows.map((row) => row.date).filter(Boolean))).sort();
    const fallbackDate = navigationTask?.start_time ? formatInZone(navigationTask.start_time, zone, 'date') : '';
    const date = dates.length === 0 ? fallbackDate : dates.length === 1 ? dates[0] : `${dates[0]} to ${dates[dates.length - 1]}`;
    const reference = navigationTask?.start_time;
    // The offset belongs to each time shown (a flight can take off before the clocks change and land after): one label when it is the same for all of them, otherwise the zone's
    // name with the offsets the list runs through (a day when the clocks change)
    const labels = Array.from(new Set(rows.flatMap((row) => [zoneLabel(row.firstIso, zone), zoneLabel(row.iso, zone), zoneLabel(row.endIso, zone)])));
    let zoneText = reference ? zoneLabel(reference, zone) : zone;
    if (labels.length === 1) zoneText = labels[0];
    else if (labels.length > 1) {
        const offsets = labels.map((label) => label.slice(label.indexOf('(') + 1, -1));
        zoneText = `${zone} (the clocks change: ${offsets.join(' then ')})`;
    }
    return {
        contest: navigationTask?.contest_name ?? '',
        task: navigationTask?.name ?? '',
        date,
        zone: zoneText,
    };
};

// ---- CSV ---------------------------------------------------------------------------------------------------------------

/** A text that a spreadsheet would run as a formula (names are typed in by users) gets a quote in front of it. */
export const csvSafe = (value: string): string => (/^[=+\-@\t\r]/.test(value) ? `'${value}` : value);

const csvCell = (value: string): string => {
    const text = csvSafe(value);
    return /[",\r\n;]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

export const CSV_HEADERS = [
    'Number',
    'Date',
    'Pilot',
    'Navigator',
    'Aircraft',
    'Aircraft type',
    'Tracker',
    'Planning',
    'Take-off',
    'Start point',
    'Landing',
    'Airspeed (kt)',
    'Tracking from',
    'Take-off or tracking start (ISO 8601)',
];

const csvRow = (row: StartListRow): string[] => [
    String(row.number),
    row.date,
    row.pilot,
    row.navigator,
    row.registration,
    row.aircraftType,
    row.tracker,
    row.planning,
    row.takeoff,
    row.startPoint,
    row.landing,
    row.airSpeed,
    row.trackingFrom,
    row.iso,
];

/**
 * The start list as a CSV file Excel opens correctly: UTF-8 with a byte order mark, one line per flight, times in the
 * contest's zone; the last column holds the instant with its offset, so the zone is in the file.
 */
export const buildCsv = (rows: StartListRow[]): string =>
    '﻿' + [CSV_HEADERS, ...rows.map(csvRow)].map((line) => line.map(csvCell).join(',')).join('\r\n') + '\r\n';

const slug = (text: string): string =>
    text
        .normalize('NFKD')
        .replace(/[̀-ͯ]/g, '')
        .replace(/[^A-Za-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .toLowerCase()
        .slice(0, 40);

/** A file name that is safe on every system: ASCII letters, digits and hyphens. */
export const csvFileName = (heading: { contest: string; task: string; date: string }): string => {
    const parts = [slug(heading.contest), slug(heading.task), slug(heading.date)].filter(Boolean);
    return `start-list-${parts.join('-') || 'task'}.csv`;
};
