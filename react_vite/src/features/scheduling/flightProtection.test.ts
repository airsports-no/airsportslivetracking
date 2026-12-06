import { describe, expect, it } from 'vitest';
import { deleteQuestion, hasFlown } from './flightProtection';

describe('hasFlown', () => {
    it('follows the server rule, which also counts a score or an uploaded track', () => {
        expect(hasFlown({ has_flown: true, contestanttrack: { calculator_started: false } })).toBe(true);
        expect(hasFlown({ has_flown: false, contestanttrack: { calculator_started: false } })).toBe(false);
    });

    it('is true once the calculator has started, finished or a gate was passed', () => {
        expect(hasFlown({ contestanttrack: { calculator_started: true } })).toBe(true);
        expect(hasFlown({ contestanttrack: { calculator_finished: true } })).toBe(true);
        expect(hasFlown({ contestanttrack: { passed_starting_gate: true } })).toBe(true);
        expect(hasFlown({ contestanttrack: { passed_finish_gate: true } })).toBe(true);
    });

    it('is false for a flight that has not flown', () => {
        expect(hasFlown({ contestanttrack: { calculator_started: false, passed_starting_gate: false } })).toBe(false);
        expect(hasFlown({})).toBe(false);
        expect(hasFlown(null)).toBe(false);
    });
});

describe('deleteQuestion', () => {
    it('names the flight, its aircraft and take-off time', () => {
        const question = deleteQuestion(
            {
                contestant_number: 7,
                takeoff_time: '2026-12-20T10:40:00Z',
                team: { crew: { member1: { first_name: 'Anna', last_name: 'Able' } }, aeroplane: { registration: 'LN-A' } },
            },
            'UTC'
        );
        expect(question).toContain('#7 Anna Able');
        expect(question).toContain('LN-A');
        expect(question).toContain('10:40');
        expect(question).toContain('cannot be undone');
    });
});
