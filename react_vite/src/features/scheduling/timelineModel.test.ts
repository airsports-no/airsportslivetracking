// A browser in Los Angeles, a contest in Oslo.
(globalThis as any).process.env.TZ = 'America/Los_Angeles';

import { describe, expect, it } from 'vitest';
import {
    aircraftOrder,
    barLabel,
    barTooltip,
    flightActions,
    flightsInTimeOrder,
    moveWarnings,
    planMove,
    stepSelection,
} from './timelineModel';

const OSLO = 'Europe/Oslo';

const flight = (id: number, takeoffIso: string, overrides: Record<string, unknown> = {}): any => {
    const takeoff = new Date(takeoffIso).getTime();
    return {
        id,
        contestant_number: id,
        adaptive_start: false,
        takeoff_time: takeoffIso,
        tracker_start_time: new Date(takeoff - 15 * 60000).toISOString(),
        finished_by_time: new Date(takeoff + 90 * 60000).toISOString(),
        landing_time: null,
        air_speed: 90,
        tracking_device: 'pilot_app',
        schedule_locked: false,
        team: {
            crew: {
                member1: { first_name: 'Anna', last_name: 'Pilot' },
                member2: { first_name: 'Bo', last_name: 'Navigator' },
            },
            aeroplane: { registration: 'LN-ABC', type: 'Cessna 172' },
        },
        ...overrides,
    };
};

// 09:00 in Oslo is 00:00 in Los Angeles
const NINE = '2026-12-20T08:00:00.000Z';

describe('the bar and its tooltip', () => {
    it('writes the number and a short name on the bar', () => {
        expect(barLabel(flight(12, NINE))).toBe('#12 Pilot');
    });

    it('gives the whole crew, the aircraft and the times in the contest zone', () => {
        const text = barTooltip(flight(12, NINE), OSLO);
        expect(text).toContain('#12 Anna Pilot / Bo Navigator');
        expect(text).toContain('LN-ABC (Cessna 172)');
        expect(text).toContain('Take-off 09:00');
        expect(text).toContain('tracked 08:45 to 10:30');
        expect(text).toContain("Pilot's app");
        expect(text).toContain('Europe/Oslo');
        expect(text).not.toContain('00:00');
    });

    it('does not promise a take-off to an adaptive start', () => {
        const text = barTooltip(flight(3, NINE, { adaptive_start: true }), OSLO);
        expect(text).toContain('Adaptive start: no fixed take-off, tracked 08:45 to 10:30');
        expect(text).not.toContain('Take-off 09:00');
    });
});

describe('a drag', () => {
    it('snaps to a whole minute and moves all three times by the same amount', () => {
        const c = flight(1, NINE);
        const dropped = new Date(NINE).getTime() + 10 * 60000 + 23000; // 10 min 23 s later
        const move = planMove(c, dropped)!;
        expect(move.to.takeoff_time).toBe('2026-12-20T08:10:00.000Z');
        expect(move.to.tracker_start_time).toBe('2026-12-20T07:55:00.000Z');
        expect(move.to.finished_by_time).toBe('2026-12-20T09:40:00.000Z');
        expect(move.from.takeoff_time).toBe(NINE);
    });

    it('rounds up from half a minute', () => {
        const move = planMove(flight(1, NINE), new Date(NINE).getTime() + 31000)!;
        expect(move.to.takeoff_time).toBe('2026-12-20T08:01:00.000Z');
    });

    it('is not a move when it comes back to where it was', () => {
        expect(planMove(flight(1, NINE), new Date(NINE).getTime() + 20000)).toBeNull();
    });

    it('moves an adaptive start by its tracker start', () => {
        const c = flight(1, NINE, { adaptive_start: true });
        const move = planMove(c, new Date(c.tracker_start_time).getTime() + 5 * 60000)!;
        expect(move.to.tracker_start_time).toBe('2026-12-20T07:50:00.000Z');
    });

    it('undo is the same save with the old times', () => {
        const c = flight(1, NINE);
        const move = planMove(c, new Date(NINE).getTime() + 600000)!;
        expect(move.from).toEqual({
            tracker_start_time: c.tracker_start_time,
            takeoff_time: c.takeoff_time,
            finished_by_time: c.finished_by_time,
        });
    });
});

describe('warnings after a drag', () => {
    const task = { start_time: '2026-12-20T07:30:00Z', finish_time: '2026-12-20T14:00:00Z' };
    const now = new Date('2026-12-20T08:20:00Z');

    it('warns about a take-off in the past, in the contest zone', () => {
        const c = flight(5, NINE);
        const to = planMove(c, new Date('2026-12-20T08:05:00Z').getTime())!.to;
        const warnings = moveWarnings(c, to, task, now, OSLO);
        expect(warnings.some((w) => w.includes('in the past') && w.includes('09:05') && w.includes('09:20'))).toBe(true);
    });

    it('warns about leaving the task window at either end', () => {
        const c = flight(5, NINE);
        const early = planMove(c, new Date('2026-12-20T07:20:00Z').getTime())!.to;
        expect(moveWarnings(c, early, task, new Date('2026-12-19T00:00:00Z'), OSLO).join(' ')).toContain('before the');
        const late = planMove(c, new Date('2026-12-20T13:30:00Z').getTime())!.to;
        expect(moveWarnings(c, late, task, new Date('2026-12-19T00:00:00Z'), OSLO).join(' ')).toContain('after the task');
    });

    it('has nothing to say about a move inside the window and in the future', () => {
        const c = flight(5, NINE);
        const to = planMove(c, new Date('2026-12-20T09:00:00Z').getTime())!.to;
        expect(moveWarnings(c, to, task, new Date('2026-12-20T07:00:00Z'), OSLO)).toEqual([]);
    });
});

describe('the keyboard', () => {
    const flights = [flight(2, '2026-12-20T10:00:00Z'), flight(1, '2026-12-20T09:00:00Z'), flight(3, '2026-12-20T11:00:00Z')];

    it('steps through the flights in the order of time', () => {
        expect(flightsInTimeOrder(flights).map((c) => c.id)).toEqual([1, 2, 3]);
        expect(stepSelection(flights, null, 1)).toBe(1);
        expect(stepSelection(flights, null, -1)).toBe(3);
        expect(stepSelection(flights, 1, 1)).toBe(2);
        expect(stepSelection(flights, 3, 1)).toBe(3);
        expect(stepSelection(flights, 1, -1)).toBe(1);
        expect(stepSelection([], null, 1)).toBeNull();
    });

    it('groups the rows by aircraft in the order of the first flight', () => {
        const other = flight(4, '2026-12-20T08:00:00Z', { team: { aeroplane: { registration: 'LN-XYZ' }, crew: {} } });
        expect(aircraftOrder([...flights, other]).map((row) => row.id)).toEqual(['LN-XYZ', 'LN-ABC']);
    });
});

describe('what can be done to the selected flight', () => {
    it('nothing without a selection', () => {
        expect(flightActions(null).canLock).toBe(false);
    });
    it('locks and removes an unlocked flight', () => {
        expect(flightActions(flight(1, NINE))).toMatchObject({ canLock: true, canDelete: true, locked: false });
    });
    it('a locked flight can be unlocked but not removed', () => {
        expect(flightActions(flight(1, NINE, { schedule_locked: true }))).toMatchObject({ canLock: true, canDelete: false, locked: true });
    });
    it('a flight that has flown can be neither', () => {
        expect(flightActions(flight(1, NINE, { has_flown: true }))).toMatchObject({ canLock: false, canDelete: false });
    });
});
