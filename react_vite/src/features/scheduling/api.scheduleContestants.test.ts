import { afterEach, describe, expect, it, vi } from 'vitest';
import { parseScheduleError, ScheduleApiError, scheduleContestants } from './api';

vi.mock('../../urls', () => ({ reverse: () => '/schedule/' }));
vi.mock('../../utils/csrf', () => ({ getCookie: () => 'token' }));

const failWith = (body: unknown, status = 400) => {
    vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue({
            ok: false,
            status,
            json: () => (body === undefined ? Promise.reject(new Error('not json')) : Promise.resolve(body)),
        }),
    );
};

afterEach(() => vi.unstubAllGlobals());

describe('the reason a scheduling run gives', () => {
    it('shows the refusal from messages, in full', async () => {
        failWith({
            status: 'error',
            messages: [
                'No schedule is possible because the locked flights cannot all hold.',
                'Stella Stall (#3) and Nils Navigator (#7) are both locked and take off 2 minutes apart; the start interval is 5 minutes.',
            ],
        });

        const error = await scheduleContestants(1, 2, {}).catch((e) => e);

        expect(error).toBeInstanceOf(ScheduleApiError);
        expect(error.message).toContain('Stella Stall (#3) and Nils Navigator (#7) are both locked');
        expect(error.messages).toHaveLength(2);
        expect(error.message).not.toBe('Failed to schedule contestants');
    });

    it('shows detail (permissions, capacity)', async () => {
        failWith({ detail: 'You do not have permission to perform this action.' }, 403);

        const error = await scheduleContestants(1, 2, {}).catch((e) => e);

        expect(error.message).toBe('You do not have permission to perform this action.');
    });

    it('shows error (an internal error)', () => {
        expect(parseScheduleError({ error: 'Scheduling failed due to an internal error.' }).message).toBe(
            'Scheduling failed due to an internal error.',
        );
    });

    it('splits a bad input out per field', () => {
        const error = parseScheduleError({
            tracker_lead_time_minutes: ['Tracker lead time must be at most the tracker switch time (10 minutes).'],
            minutes_for_crew_switch: ['Must be at least 0.'],
        });

        expect(error.fieldErrors).toEqual({
            tracker_lead_time_minutes: 'Tracker lead time must be at most the tracker switch time (10 minutes).',
            minutes_for_crew_switch: 'Must be at least 0.',
        });
    });

    it('still says something when the answer is not JSON (a gateway error)', async () => {
        failWith(undefined, 502);

        const error = await scheduleContestants(1, 2, {}).catch((e) => e);

        expect(error.message).toBe('Failed to schedule contestants');
    });
});

describe('a refusal because the run would not do what was shown', () => {
    it('carries the code and the plan the run would make now', () => {
        const error = parseScheduleError({
            status: 'error',
            code: 'plan_changed',
            messages: ['This run would not do what was shown to you.'],
            plan: { fingerprint: 'new', deletions: [], retimed: [], created: [], kept_self_booked: [], needs_confirmation: true },
        });
        expect(error.code).toBe('plan_changed');
        expect(error.plan.fingerprint).toBe('new');
        expect(error.messages[0]).toContain('would not do what was shown');
    });

    it('carries the warnings of the new plan', () => {
        const error = parseScheduleError({
            status: 'error',
            code: 'plan_changed',
            messages: ['Something changed.'],
            plan: { fingerprint: 'new' },
            warnings: ['1 flight is scheduled to land after the task\'s finish time'],
        });
        expect(error.warnings).toEqual(['1 flight is scheduled to land after the task\'s finish time']);
    });
});
