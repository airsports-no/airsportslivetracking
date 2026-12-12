import { describe, expect, it } from 'vitest';
import type { Contestant } from '../types';
import { contestantsToRefetch, RECENTLY_FINISHED_WINDOW_MS } from './refetchSelection';

const now = new Date('2026-01-01T12:00:00Z');
const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();

function make(id: number, finished: boolean, finishedAgoMs: number, lastPosAgoMs?: number): Contestant {
    return {
        id,
        contestanttrack: { calculator_finished: finished },
        finished_by_time: ago(finishedAgoMs),
        last_position_time: lastPosAgoMs === undefined ? null : ago(lastPosAgoMs),
    } as unknown as Contestant;
}

describe('contestantsToRefetch', () => {
    it('always includes contestants whose calculator has not finished', () => {
        const c = make(1, false, 100 * 3600 * 1000);
        expect(contestantsToRefetch([c], now)).toEqual([c]);
    });

    it('includes a recently finished contestant (missed positions)', () => {
        const c = make(1, true, 3600 * 1000);
        expect(contestantsToRefetch([c], now)).toEqual([c]);
    });

    it('excludes a contestant that finished long ago', () => {
        const c = make(1, true, RECENTLY_FINISHED_WINDOW_MS + 60000);
        expect(contestantsToRefetch([c], now)).toEqual([]);
    });

    it('uses the later of finished_by_time and last_position_time', () => {
        const c = make(1, true, RECENTLY_FINISHED_WINDOW_MS + 60000, 60000);
        expect(contestantsToRefetch([c], now)).toEqual([c]);
    });

    it('skips undefined entries', () => {
        expect(contestantsToRefetch([undefined, null], now)).toEqual([]);
    });
});
