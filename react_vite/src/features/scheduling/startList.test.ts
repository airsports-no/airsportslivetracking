// A browser in Los Angeles, a contest in Oslo.
(globalThis as any).process.env.TZ = 'America/Los_Angeles';

import { describe, expect, it } from 'vitest';
import { buildCsv, buildStartList, csvFileName, csvSafe, startListHeading } from './startList';

const OSLO = 'Europe/Oslo';

const flight = (id: number, takeoffIso: string, overrides: Record<string, unknown> = {}): any => ({
    id,
    contestant_number: id,
    adaptive_start: false,
    takeoff_time: takeoffIso,
    tracker_start_time: new Date(new Date(takeoffIso).getTime() - 15 * 60000).toISOString(),
    finished_by_time: new Date(new Date(takeoffIso).getTime() + 90 * 60000).toISOString(),
    landing_time_after_final_gate: new Date(new Date(takeoffIso).getTime() + 80 * 60000).toISOString(),
    minutes_to_starting_point: 5,
    air_speed: 90,
    tracking_device: 'device',
    tracker_device_id: '1234',
    team: {
        crew: { member1: { first_name: 'Anna', last_name: 'Pilot' }, member2: { first_name: 'Bo', last_name: 'Navigator' } },
        aeroplane: { registration: 'LN-ABC', type: 'Cessna 172' },
    },
    ...overrides,
});

const task = (flights: any[]) => ({
    name: 'Task "A", Oslo',
    contest_name: 'Spring Cup',
    start_time: '2026-12-20T07:30:00Z',
    planning_time: 45,
    contestant_set: flights,
});

const teamOf = (firstName: string, lastName: string) => ({
    crew: { member1: { first_name: firstName, last_name: lastName } },
    aeroplane: { registration: 'LN-A' },
});

describe('the start list', () => {
    it('has the whole crew, the aircraft, the tracker and the times of the contest zone', () => {
        const { rows } = buildStartList(task([flight(1, '2026-12-20T08:00:00Z')]), OSLO);
        expect(rows[0]).toMatchObject({
            number: 1,
            pilot: 'Anna Pilot',
            navigator: 'Bo Navigator',
            registration: 'LN-ABC',
            aircraftType: 'Cessna 172',
            tracker: 'Tracker 1234',
            planning: '08:15',
            takeoff: '09:00',
            startPoint: '09:05',
            landing: '10:20',
            airSpeed: '90',
            iso: '2026-12-20T09:00:00+01:00',
        });
    });

    it('is sorted by take-off and shows the date column only for a task on more than one day', () => {
        const one = buildStartList(task([flight(2, '2026-12-20T09:00:00Z'), flight(1, '2026-12-20T08:00:00Z')]), OSLO);
        expect(one.rows.map((r) => r.number)).toEqual([1, 2]);
        expect(one.multiDay).toBe(false);
        // 23:30 UTC is already the next day in Oslo
        const two = buildStartList(task([flight(1, '2026-12-20T08:00:00Z'), flight(2, '2026-12-20T23:30:00Z')]), OSLO);
        expect(two.multiDay).toBe(true);
        expect(two.rows.map((r) => r.date)).toEqual(['2026-12-20', '2026-12-21']);
    });

    it('does not give an adaptive start a take-off or a planning time', () => {
        const list = buildStartList(task([flight(1, '2026-12-20T08:00:00Z', { adaptive_start: true })]), OSLO);
        expect(list.hasAdaptive).toBe(true);
        expect(list.rows[0]).toMatchObject({ planning: '', takeoff: '', startPoint: 'Adaptive', trackingFrom: '08:45' });
        expect(list.rows[0].iso).toBe('2026-12-20T08:45:00+01:00');
    });

    it('says contest, task, date and zone at the top', () => {
        const list = buildStartList(task([flight(1, '2026-12-20T08:00:00Z')]), OSLO);
        const heading = startListHeading(task([flight(1, '2026-12-20T08:00:00Z')]), OSLO, list.rows);
        expect(heading).toMatchObject({ contest: 'Spring Cup', task: 'Task "A", Oslo', date: '2026-12-20' });
        expect(heading.zone).toContain('Europe/Oslo');
        expect(heading.zone).toContain('UTC+01:00');
    });

    it('does not claim one offset for a list that runs over the end of summer time (Oslo, 2026-10-25)', () => {
        // 22:30 UTC is 00:30 CEST (+02:00); 01:30 UTC is 02:30 CET (+01:00)
        const flights = [flight(1, '2026-10-24T22:30:00Z'), flight(2, '2026-10-25T01:30:00Z')];
        const heading = startListHeading({ ...task(flights), start_time: '2026-10-24T22:30:00Z' }, OSLO, buildStartList(task(flights), OSLO).rows);
        expect(heading.zone).toContain('Europe/Oslo');
        expect(heading.zone).toContain('UTC+02:00');
        expect(heading.zone).toContain('UTC+01:00');
    });

    it('counts the landing too: one flight that takes off before the clocks change and lands after', () => {
        // 00:30 UTC is 02:30 CEST (+02:00); the landing at 02:00 UTC is 03:00 CET (+01:00)
        const flights = [flight(1, '2026-10-25T00:30:00Z', { finished_by_time: '2026-10-25T02:00:00Z', landing_time_after_final_gate: '2026-10-25T02:00:00Z' })];
        const heading = startListHeading({ ...task(flights), start_time: '2026-10-25T00:30:00Z' }, OSLO, buildStartList(task(flights), OSLO).rows);
        expect(heading.zone).toContain('UTC+02:00');
        expect(heading.zone).toContain('UTC+01:00');
    });

    it('counts the planning time too: planning before the clocks change, take-off and landing after', () => {
        // Take-off 01:15 UTC is 02:15 CET (+01:00); tracking opens 15 minutes earlier, 01:00 UTC, already CET; a planning
        // time 45 minutes before take-off, 00:30 UTC, is 02:30 CEST (+02:00)
        const flights = [flight(1, '2026-10-25T01:15:00Z')];
        const withPlanning = { ...task(flights), start_time: '2026-10-25T01:15:00Z', planning_time: 45 };
        const heading = startListHeading(withPlanning, OSLO, buildStartList(withPlanning, OSLO).rows);
        expect(heading.zone).toContain('UTC+02:00');
        expect(heading.zone).toContain('UTC+01:00');
    });

    it('gives the date range from the earliest and latest displayed date, whatever the row order', () => {
        // The normal flight (take-off 00:05 on the 21st) comes first in row order, but the adaptive flight, whose take-off
        // is 00:10, shows the date its tracking opens, the 20th
        const flights = [
            flight(1, '2026-12-21T00:05:00Z'),
            flight(2, '2026-12-21T00:10:00Z', { adaptive_start: true, tracker_start_time: '2026-12-20T23:55:00Z' }),
        ];
        const list = buildStartList(task(flights), 'UTC');
        expect(list.rows.map((row) => row.date)).toEqual(['2026-12-21', '2026-12-20']);
        expect(startListHeading(task(flights), 'UTC', list.rows).date).toBe('2026-12-20 to 2026-12-21');
    });
});

describe('the CSV file', () => {
    it('starts with a byte order mark so that Excel reads it as UTF-8, and has a line per flight', () => {
        const { rows } = buildStartList(task([flight(1, '2026-12-20T08:00:00Z'), flight(2, '2026-12-20T09:00:00Z')]), OSLO);
        const csv = buildCsv(rows);
        expect(csv.charCodeAt(0)).toBe(0xfeff);
        const lines = csv.trim().split('\r\n');
        expect(lines).toHaveLength(3);
        expect(lines[0]).toContain('Take-off or tracking start (ISO 8601)');
        expect(lines[1]).toContain('2026-12-20T09:00:00+01:00');
        expect(lines[1]).toContain('09:00');
    });

    it('quotes cells with commas, quotes and line breaks', () => {
        const rows = buildStartList(task([flight(1, '2026-12-20T08:00:00Z', { team: teamOf('Ann, "Annie"', 'Ås') })]), OSLO).rows;
        expect(buildCsv(rows)).toContain('"Ann, ""Annie"" Ås"');
    });

    it('does not let a name run as a formula in a spreadsheet', () => {
        expect(csvSafe('=HYPERLINK("http://x")')).toBe(`'=HYPERLINK("http://x")`);
        expect(csvSafe('+1')).toBe("'+1");
        expect(csvSafe('-2')).toBe("'-2");
        expect(csvSafe('@SUM(A1)')).toBe("'@SUM(A1)");
        expect(csvSafe('Anna')).toBe('Anna');
        const rows = buildStartList(task([flight(1, '2026-12-20T08:00:00Z', { team: teamOf('=cmd', '|calc') })]), OSLO).rows;
        expect(buildCsv(rows)).toContain("'=cmd |calc");
    });

    it('has a file name that is safe whatever the names are', () => {
        expect(csvFileName({ contest: 'Spring Cup', task: 'Task "A", Oslo', date: '2026-12-20' })).toBe(
            'start-list-spring-cup-task-a-oslo-2026-12-20.csv',
        );
        expect(csvFileName({ contest: 'Ærø/Åre: ../..', task: '', date: '' })).toMatch(/^start-list-[a-z0-9-]+\.csv$/);
        expect(csvFileName({ contest: 'Åre', task: '', date: '' })).toBe('start-list-are.csv');
        expect(csvFileName({ contest: '', task: '', date: '' })).toBe('start-list-task.csv');
    });
});
