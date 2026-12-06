// @vitest-environment jsdom
import React, { act, useState } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import SchedulingForm from './SchedulingForm';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const contestTeams = [
    { id: 1, team: { id: 11, crew: { member1: { id: 101, first_name: 'Anna', last_name: 'Able' } }, aeroplane: { registration: 'LN-A' } } },
    { id: 2, team: { id: 12, crew: { member1: { id: 102, first_name: 'Bo', last_name: 'Baker' } }, aeroplane: { registration: 'LN-B' } } },
];

const makeTask = (overrides: Record<string, unknown> = {}) => ({
    start_time: '2026-12-20T09:00:00Z',
    planning_time: 45,
    schedule_start_time: null,
    time_zone: 'UTC',
    contestant_set: [{ id: 501, team: { id: 11 } }, { id: 502, team: { id: 12 } }],
    ...overrides,
});

describe('SchedulingForm', () => {
    let container: HTMLDivElement;
    let root: Root;
    let onSubmit: ReturnType<typeof vi.fn<(data: any) => void>>;

    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
        onSubmit = vi.fn<(data: any) => void>();
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
        vi.useRealTimers();
    });

    const Harness: React.FC<{ task: any; fieldErrors?: Record<string, string> }> = ({ task, fieldErrors }) => {
        const [first, setFirst] = useState<any>(null);
        return (
            <SchedulingForm
                contestTeams={contestTeams}
                navigationTask={task}
                firstTakeoffTime={first}
                setFirstTakeoffTime={setFirst}
                onSubmit={onSubmit}
                fieldErrors={fieldErrors}
            />
        );
    };

    const input = (name: string) => container.querySelector<HTMLInputElement>(`#schedule-${name}`)!;
    const checkboxes = () => Array.from(container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'));

    it('defaults Takeoff Time to the first take-off of a task that has not started, not to now', () => {
        vi.setSystemTime(new Date('2026-12-19T20:30:00Z'));

        act(() => root.render(<Harness task={makeTask()} />));

        expect(input('first_takeoff_time').value).toBe('2026-12-20T09:45');
        expect(input('next_takeoff_time').value).toBe('2026-12-20T09:45');
    });

    it('defaults Takeoff Time to now plus the planning time for a task under way', () => {
        vi.setSystemTime(new Date('2026-12-20T10:10:30Z'));

        act(() => root.render(<Harness task={makeTask()} />));

        expect(input('first_takeoff_time').value).toBe('2026-12-20T09:45');
        expect(input('next_takeoff_time').value).toBe('2026-12-20T10:56');
    });

    it('does not recompute Takeoff Time, or reset the ticked teams, when the task reloads after a lock toggle', () => {
        vi.setSystemTime(new Date('2026-12-20T10:10:30Z'));
        const task = makeTask();
        act(() => root.render(<Harness task={task} />));
        act(() => checkboxes()[1].click()); // untick the second team
        expect(checkboxes().map((c) => c.checked)).toEqual([true, false]);

        vi.setSystemTime(new Date('2026-12-20T10:40:00Z'));
        act(() => root.render(<Harness task={{ ...task, contestant_set: task.contestant_set.map((c) => ({ ...c })) }} />));

        expect(checkboxes().map((c) => c.checked)).toEqual([true, false]);
        expect(input('next_takeoff_time').value).toBe('2026-12-20T10:56');
    });

    it('has no Optimise checkbox and marks the number inputs with min, step and required', () => {
        act(() => root.render(<Harness task={makeTask()} />));

        expect(container.textContent).not.toContain('Optimise');
        const start = input('minutes_between_contestants_at_start');
        expect(start.min).toBe('1');
        expect(start.step).toBe('1');
        expect(start.required).toBe(true);
        expect(input('minutes_for_aircraft_switch').min).toBe('0');
        expect(input('first_takeoff_time').required).toBe(true);
        expect(input('next_takeoff_time').required).toBe(true);
    });

    it('shows the time zone beside both time fields', () => {
        act(() => root.render(<Harness task={makeTask({ time_zone: 'Europe/Oslo' })} />));

        const labels = Array.from(container.querySelectorAll('label')).filter((l) => /Reschedule From|Takeoff Time/.test(l.textContent ?? ''));
        expect(labels).toHaveLength(2);
        labels.forEach((label) => expect(label.textContent).toContain('Europe/Oslo'));
    });

    it('shows each server complaint next to its field and marks the field', () => {
        act(() =>
            root.render(
                <Harness
                    task={makeTask()}
                    fieldErrors={{ tracker_lead_time_minutes: 'Tracker lead time must be at most the tracker switch time (10 minutes).' }}
                />,
            ),
        );

        const field = input('tracker_lead_time_minutes');
        expect(field.getAttribute('aria-invalid')).toBe('true');
        expect(field.className).toContain('input-error');
        expect(container.querySelector('#schedule-tracker_lead_time_minutes-error')!.textContent).toContain('at most the tracker switch time');
        expect(input('minutes_for_crew_switch').getAttribute('aria-invalid')).toBeNull();
    });

    it('sends an empty number field as empty, not as 0', () => {
        act(() => root.render(<Harness task={makeTask()} />));
        act(() => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input('minutes_for_crew_switch'), '');
            input('minutes_for_crew_switch').dispatchEvent(new Event('input', { bubbles: true }));
        });

        act(() => container.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));

        expect(onSubmit).toHaveBeenCalledTimes(1);
        const sent = onSubmit.mock.calls[0][0];
        expect(sent.minutes_for_crew_switch).toBe('');
        expect(sent.minutes_between_contestants_at_start).toBe(5);
        expect(sent).not.toHaveProperty('optimise');
    });
});
