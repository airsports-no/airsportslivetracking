import { describe, expect, it } from 'vitest';
import { clampToSpan, clockAfterSelectionChange, flightSpan, ReplaySpan, unionSpan, wholeSpan } from './replaySpan';

describe('flightSpan', () => {
    it('runs from the first to the last position with a minute either side', () => {
        const span = flightSpan([
            { time: '2026-10-24T10:05:00Z' },
            { time: '2026-10-24T10:00:00Z' },
            { time: '2026-10-24T10:42:30Z' },
        ])!;
        expect(span.start.toISOString()).toBe('2026-10-24T09:59:00.000Z');
        expect(span.end.toISOString()).toBe('2026-10-24T10:43:30.000Z');
    });

    it('is null without positions', () => {
        expect(flightSpan([])).toBeNull();
        expect(flightSpan(undefined)).toBeNull();
    });
});

describe('clampToSpan', () => {
    const span = { start: new Date('2026-10-24T10:00:00Z'), end: new Date('2026-10-24T11:00:00Z') };
    it('keeps a time inside the span and moves one outside to the nearest end', () => {
        const inside = new Date('2026-10-24T10:30:00Z');
        expect(clampToSpan(inside, span)).toBe(inside);
        expect(clampToSpan(new Date('2026-10-24T09:00:00Z'), span)).toBe(span.start);
        expect(clampToSpan(new Date('2026-10-24T12:00:00Z'), span)).toBe(span.end);
    });
});

const at = (hhmm: string) => new Date(`2026-12-27T${hhmm}:00Z`);
const span = (start: string, end: string): ReplaySpan => ({ start: at(start), end: at(end) });

describe('wholeSpan', () => {
    it('runs from the first to the last position of anyone, without a margin', () => {
        const whole = wholeSpan({
            1: [{ time: '2026-12-27T06:20:00Z' }, { time: '2026-12-27T06:34:00Z' }],
            2: [{ time: '2026-12-27T06:25:00Z' }, { time: '2026-12-27T06:50:00Z' }],
        })!;
        expect(whole).toEqual(span('06:20', '06:50'));
    });

    it('is null without positions', () => {
        expect(wholeSpan({})).toBeNull();
        expect(wholeSpan({ 1: [] })).toBeNull();
    });

    it('follows positions that arrive later (a new array for the contestant)', () => {
        const first = [{ time: '2026-12-27T06:20:00Z' }];
        expect(wholeSpan({ 1: first })).toEqual(span('06:20', '06:20'));
        expect(wholeSpan({ 1: [...first, { time: '2026-12-27T06:40:00Z' }] })).toEqual(span('06:20', '06:40'));
    });
});

describe('unionSpan', () => {
    it('covers both spans, or is the one there is', () => {
        expect(unionSpan(span('06:20', '06:35'), span('06:25', '06:50'))).toEqual(span('06:20', '06:50'));
        expect(unionSpan(span('06:20', '06:35'), null)).toEqual(span('06:20', '06:35'));
        expect(unionSpan(null, null)).toBeNull();
    });
});

describe('clockAfterSelectionChange', () => {
    const first = span('06:20', '06:35');
    const later = span('06:25', '06:50');
    const earlier = span('06:10', '06:30');

    it('moves a replay that reached the end of the previous pilot to the end of the next one', () => {
        expect(clockAfterSelectionChange(first.end, first, later)).toEqual(later.end);
        expect(clockAfterSelectionChange(first.end, first, earlier)).toEqual(earlier.end);
    });

    it('leaves a clock in the middle of the previous flight alone', () => {
        expect(clockAfterSelectionChange(at('06:30'), first, later)).toBeNull();
    });

    it('moves to the end of the whole replay when the selection is cleared at the end of a flight', () => {
        const whole = span('06:00', '07:10');
        expect(clockAfterSelectionChange(first.end, first, whole)).toEqual(whole.end);
        expect(clockAfterSelectionChange(at('06:30'), first, whole)).toBeNull();
    });

    it('does nothing without a previous or a new span', () => {
        expect(clockAfterSelectionChange(first.end, null, later)).toBeNull();
        expect(clockAfterSelectionChange(first.end, first, null)).toBeNull();
        expect(clockAfterSelectionChange(later.end, later, later)).toBeNull();
    });

    it('shows a later-landing pilot finished after the first pilot was replayed to the end', () => {
        // The live map's two effects in order: the clock is moved into the new span, then follows its end.
        const select = (time: Date, previous: ReplaySpan, next: ReplaySpan) => {
            const clamped = clampToSpan(time, next) === time ? time : next.start;
            return clockAfterSelectionChange(time, previous, next) ?? clamped;
        };
        // Before the fix the clock stayed at 06:35, inside the second flight, whose last gates were still to come.
        expect(select(first.end, first, later)).toEqual(later.end);
        // Selecting the first pilot again shows them finished as well.
        expect(select(later.end, later, first)).toEqual(first.end);
    });
});
