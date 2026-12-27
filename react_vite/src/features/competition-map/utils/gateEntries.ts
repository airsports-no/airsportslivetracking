import { ScoreLogEntry } from '../types';

/** The turnpoint hunt's sequence bonus (display/calculators/gate_calculator.py). */
export const SEQUENCE_BONUS_SCORE_TYPE = 'turnpoint_hunt_sequence_bonus';

/**
 * Entries logged on a gate, with a planned and an actual time, that are not the gate's own result: the hunt's sequence
 * bonus (logged on the last gate at the end of the flight), its maximum duration and 2.B2's fuel endurance (timed
 * against their deadline). The server's gate results leave them out of the gate's points and offset too
 * (NOT_GATE_RESULT_SCORE_TYPES in display/services/gate_results.py, the same list).
 */
export const NOT_GATE_RESULT_SCORE_TYPES: ReadonlySet<string> = new Set([
    SEQUENCE_BONUS_SCORE_TYPE,
    'turnpoint_hunt_maximum_duration_exceeded',
    'limited_fuel_deadline_exceeded',
]);

/** The entry is a gate's own timing result: it has the gate's planned and actual time and is about the gate. */
export function isGateResultEntry(entry: ScoreLogEntry): boolean {
    return !!(entry.planned && entry.actual) && !NOT_GATE_RESULT_SCORE_TYPES.has(entry.score_type ?? '');
}

/** The sequence bonus entries of a log. */
export function sequenceBonusEntries(entries: readonly ScoreLogEntry[]): ScoreLogEntry[] {
    return entries.filter(entry => entry.score_type === SEQUENCE_BONUS_SCORE_TYPE);
}
