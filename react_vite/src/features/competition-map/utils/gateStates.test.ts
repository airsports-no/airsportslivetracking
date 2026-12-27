import { describe, expect, it } from 'vitest';
import { GateResult } from '../types';
import { gateResultsAt, gateStates, inCrossingOrder } from './gateStates';

const gate = (name: string, actual: string | null, missed = false): GateResult => ({
    gate: name, type: 'tp', time_check: true, hidden: false, planned: null, actual, offset_seconds: null, missed, points: 0,
});

const flight = [
    gate('SP', '2026-10-24T10:00:00Z'),
    gate('TP1', '2026-10-24T10:05:00Z'),
    gate('TP2', null, true),
    gate('TP3', '2026-10-24T10:15:00Z'),
    gate('FP', null),
];

describe('gateStates', () => {
    it('shows the whole flight once it is over', () => {
        expect(gateStates(flight, new Date('2026-10-24T11:00:00Z'))).toEqual(['crossed', 'crossed', 'missed', 'crossed', 'next']);
    });

    it('shows the flight as it was at a moment of the replay', () => {
        // TP2 was missed, but that is only known once TP3 is crossed
        expect(gateStates(flight, new Date('2026-10-24T10:06:00Z'))).toEqual(['crossed', 'crossed', 'next', 'ahead', 'ahead']);
    });

    it('counts a miss at once where misses are known (live, or the end of a replay)', () => {
        const unfinished = [gate('SP', '2026-10-24T10:00:00Z'), gate('TP1', null, true), gate('FP', null)];
        expect(gateStates(unfinished, new Date('2026-10-24T11:00:00Z'))).toEqual(['crossed', 'next', 'ahead']);
        expect(gateStates(unfinished, new Date('2026-10-24T11:00:00Z'), true)).toEqual(['crossed', 'missed', 'next']);
    });

    it('lists gates in crossing order where the pilot chooses the order', () => {
        const hunt = [gate('A', '2026-10-24T10:20:00Z'), gate('B', null), gate('C', '2026-10-24T10:10:00Z')];
        expect(inCrossingOrder(hunt, new Date('2026-10-24T11:00:00Z')).map(r => `${r.result.gate} ${r.state}`))
            .toEqual(['C crossed', 'A crossed', 'B ahead']);
    });

    it('has the starting point next before anything is crossed', () => {
        expect(gateStates(flight, new Date('2026-10-24T09:00:00Z'))).toEqual(['next', 'ahead', 'ahead', 'ahead', 'ahead']);
    });
});

describe('gateResultsAt', () => {
    const scored = [
        { ...gate('SP', '2026-10-24T10:00:00Z'), offset_seconds: 1, points: 200 },
        { ...gate('TP1', '2026-10-24T10:05:00Z'), offset_seconds: 3, points: 100 },
        { ...gate('TP2', null, true), points: -100 },
        { ...gate('TP3', '2026-10-24T10:15:00Z'), offset_seconds: 0, points: 200 },
    ];
    it('shows nothing of the flight before take-off', () => {
        const before = gateResultsAt(scored, new Date('2026-10-24T09:50:00Z'));
        expect(before.map(r => r.actual)).toEqual([null, null, null, null]);
        expect(before.map(r => r.points)).toEqual([0, 0, 0, 0]);
        expect(before.every(r => r.offset_seconds === null && !r.missed)).toBe(true);
    });
    it('shows the gates crossed by the replay time with their offsets and points', () => {
        const during = gateResultsAt(scored, new Date('2026-10-24T10:06:00Z'));
        expect(during.map(r => r.points)).toEqual([200, 100, 0, 0]);
        expect(during[1].offset_seconds).toBe(3);
        expect(during[3].actual).toBeNull();
    });
    it('counts a miss once a later gate is crossed, or at the end', () => {
        expect(gateResultsAt(scored, new Date('2026-10-24T10:16:00Z'))[2]).toMatchObject({ missed: true, points: -100 });
        expect(gateResultsAt(scored.slice(0, 3), new Date('2026-10-24T10:16:00Z'))[2]).toMatchObject({ missed: false, points: 0 });
        expect(gateResultsAt(scored.slice(0, 3), new Date('2026-10-24T10:16:00Z'), true)[2]).toMatchObject({ missed: true });
    });
});
