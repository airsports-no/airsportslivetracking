import { describe, expect, it } from 'vitest';
import { clearFieldErrors, defaultRescheduleFrom, defaultTakeoffTime, isLandingTask, mergeTeamSelection } from './schedulingDefaults';

describe('isLandingTask', () => {
    it('takes a list of types and the older single string', () => {
        expect(isLandingTask({ scorecard: { task_type: ['landing'] } })).toBe(true);
        expect(isLandingTask({ scorecard: { task_type: 'landing' } })).toBe(true);
        expect(isLandingTask({ scorecard: { task_type: ['precision'] } })).toBe(false);
        expect(isLandingTask({ scorecard: { task_type: 'precision' } })).toBe(false);
        expect(isLandingTask({ scorecard: {} })).toBe(false);
        expect(isLandingTask(null)).toBe(false);
    });
});

const task = (overrides: Record<string, unknown> = {}) => ({
    start_time: '2026-12-20T09:00:00Z',
    planning_time: 45,
    schedule_start_time: null,
    ...overrides,
});

describe('default Reschedule From and Takeoff Time', () => {
    it('start at the first take-off of a task that has not begun, not at now', () => {
        const evening = new Date('2026-12-19T20:30:00Z');
        const from = defaultRescheduleFrom(task());

        expect(from.toISOString()).toBe('2026-12-20T09:45:00.000Z');
        expect(defaultTakeoffTime(task(), from, evening).toISOString()).toBe('2026-12-20T09:45:00.000Z');
    });

    it('use the time of the last run for Reschedule From, and never put Takeoff Time before it', () => {
        const t = task({ schedule_start_time: '2026-12-20T11:00:00Z' });
        const from = defaultRescheduleFrom(t);

        expect(from.toISOString()).toBe('2026-12-20T11:00:00.000Z');
        expect(defaultTakeoffTime(t, from, new Date('2026-12-19T20:30:00Z')).toISOString()).toBe('2026-12-20T11:00:00.000Z');
    });

    it('start at now plus the planning time, rounded up to a minute, for a task that is under way', () => {
        const now = new Date('2026-12-20T10:10:30Z');
        const from = defaultRescheduleFrom(task());

        expect(defaultTakeoffTime(task(), from, now).toISOString()).toBe('2026-12-20T10:56:00.000Z');
    });

    it('are never earlier than Reschedule From for a task that is under way', () => {
        const t = task({ schedule_start_time: '2026-12-20T14:00:00Z' });
        const from = defaultRescheduleFrom(t);

        expect(defaultTakeoffTime(t, from, new Date('2026-12-20T10:10:30Z')).toISOString()).toBe('2026-12-20T14:00:00.000Z');
    });
});

describe('mergeTeamSelection', () => {
    const teams = [
        { id: 1, team: { id: 11 } },
        { id: 2, team: { id: 12 } },
        { id: 3, team: { id: 13 } },
    ];
    const flight = (teamId: number) => ({ team: { id: teamId } });

    it('ticks the teams that have a flight the first time', () => {
        const merged = mergeTeamSelection(null, teams, [flight(11), flight(12)]);

        expect(merged.selected).toEqual([1, 2]);
    });

    it('keeps the organiser untick when the same flights arrive again as a new list (a lock toggle or a drag)', () => {
        const first = mergeTeamSelection(null, teams, [flight(11), flight(12)]);
        const afterUntick = { ...first, selected: [1] };

        const again = mergeTeamSelection(afterUntick, teams, [flight(11), flight(12)]);

        expect(again).toBe(afterUntick);
        expect(again.selected).toEqual([1]);
    });

    it('adds only a team that newly gets a flight', () => {
        const first = mergeTeamSelection(null, teams, [flight(11)]);
        const afterUntick = { ...first, selected: [] };

        const again = mergeTeamSelection(afterUntick, teams, [flight(11), flight(13)]);

        expect(again.selected).toEqual([3]);
    });
});

describe('clearFieldErrors', () => {
    const errors = {
        tracker_lead_time_minutes: 'Lead time must be at most 15.',
        minutes_for_crew_switch: 'Must be at least 0.',
        next_takeoff_time: 'Too early.',
    };

    it('clears the error of the edited field and of the field it depends on, and keeps the others', () => {
        expect(clearFieldErrors(errors, 'minutes_for_tracker_switch')).toEqual({
            minutes_for_crew_switch: 'Must be at least 0.',
            next_takeoff_time: 'Too early.',
        });
        expect(clearFieldErrors(errors, 'first_takeoff_time')).toEqual({
            tracker_lead_time_minutes: 'Lead time must be at most 15.',
            minutes_for_crew_switch: 'Must be at least 0.',
        });
    });

    it('returns the same object when nothing is affected', () => {
        expect(clearFieldErrors(errors, 'minutes_for_aircraft_switch')).toBe(errors);
    });
});
