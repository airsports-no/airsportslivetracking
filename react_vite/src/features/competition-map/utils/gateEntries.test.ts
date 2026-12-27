import { describe, expect, it } from 'vitest';
import { ScoreLogEntry } from '../types';
import { isGateResultEntry, sequenceBonusEntries } from './gateEntries';

const entry = (overrides: Partial<ScoreLogEntry>): ScoreLogEntry => ({
    id: 1, time: '2026-12-27T06:27:14Z', gate: 'CP3', message: '', string: '', points: 0, type: 'information', contestant: 1,
    ...overrides,
});

describe('isGateResultEntry', () => {
    it('is a gate timing result with a planned and an actual time', () => {
        expect(isGateResultEntry(entry({ planned: '2026-12-27T06:27:14Z', actual: '2026-12-27T06:27:15Z' }))).toBe(true);
        expect(isGateResultEntry(entry({ planned: null, actual: '2026-12-27T06:27:15Z' }))).toBe(false);
    });
    it('is not the hunt sequence bonus nor a deadline passed at the gate', () => {
        const times = { planned: '2026-12-27T06:27:14Z', actual: '2026-12-27T06:28:14Z' };
        expect(isGateResultEntry(entry({ ...times, score_type: 'turnpoint_hunt_sequence_bonus' }))).toBe(false);
        expect(isGateResultEntry(entry({ ...times, score_type: 'limited_fuel_deadline_exceeded' }))).toBe(false);
        expect(isGateResultEntry(entry({ ...times, score_type: 'turnpoint_hunt_maximum_duration_exceeded' }))).toBe(false);
        expect(sequenceBonusEntries([entry({ score_type: 'turnpoint_hunt_sequence_bonus' }), entry({})])).toHaveLength(1);
    });
});
