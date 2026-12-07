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

const threeTeams = [
    ...contestTeams,
    { id: 3, team: { id: 13, crew: { member1: { id: 103, first_name: 'Cy', last_name: 'Carter' } }, aeroplane: { registration: 'LN-C' } } },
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

    const Harness: React.FC<{
        task: any;
        fieldErrors?: Record<string, string>;
        teams?: any[];
        onFieldChange?: (field: string) => void;
    }> = ({ task, fieldErrors, teams = contestTeams, onFieldChange }) => {
        const [first, setFirst] = useState<any>(null);
        return (
            <SchedulingForm
                onFieldChange={onFieldChange}
                contestTeams={teams}
                navigationTask={task}
                firstTakeoffTime={first}
                setFirstTakeoffTime={setFirst}
                onSubmit={onSubmit}
                fieldErrors={fieldErrors}
            />
        );
    };

    const input = (name: string) => container.querySelector<HTMLInputElement>(`#schedule-${name}`)!;
    // The team checkboxes (not "Also reschedule flights pilots booked themselves")
    const checkboxes = () =>
        Array.from(container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')).filter(c => c.name !== 'include_self_booked');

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

    it('keeps the flights pilots booked themselves unless the box is ticked, and sends the choice', () => {
        act(() => root.render(<Harness task={makeTask()} />));
        const submit = () =>
            act(() => container.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));

        const box = container.querySelector<HTMLInputElement>('input[name="include_self_booked"]')!;
        expect(box.checked).toBe(false);
        expect(container.textContent).toContain('Also reschedule flights pilots booked themselves');
        submit();
        expect(onSubmit.mock.calls[0][0].include_self_booked).toBe(false);

        act(() => box.click());
        submit();
        expect(onSubmit.mock.calls[1][0].include_self_booked).toBe(true);
    });

    it('does not show the option for flights pilots booked themselves on a landing task', () => {
        act(() => root.render(<Harness task={{ ...makeTask(), scorecard: { task_type: ['landing'] } }} />));
        expect(container.querySelector('input[name="include_self_booked"]')).toBeNull();
        expect(container.textContent).not.toContain('Also reschedule flights pilots booked themselves');
    });

    it('does not tick a team the organiser unticked when another team gains a flight', () => {
        vi.setSystemTime(new Date('2026-12-19T20:30:00Z'));
        const task = makeTask();
        act(() => root.render(<Harness task={task} teams={threeTeams} />));
        act(() => checkboxes()[1].click()); // untick team 2
        expect(checkboxes().map((c) => c.checked)).toEqual([true, false, false]);

        const withNewFlight = { ...task, contestant_set: [...task.contestant_set, { id: 503, team: { id: 13 } }] };
        act(() => root.render(<Harness task={withNewFlight} teams={threeTeams} />));

        expect(checkboxes().map((c) => c.checked)).toEqual([true, false, true]);
    });

    it('references the visible error from both datetime inputs', () => {
        act(() =>
            root.render(
                <Harness task={makeTask()} fieldErrors={{ first_takeoff_time: 'Bad first.', next_takeoff_time: 'Bad next.' }} />,
            ),
        );

        expect(input('first_takeoff_time').getAttribute('aria-describedby')).toBe('schedule-first_takeoff_time-error');
        expect(input('next_takeoff_time').getAttribute('aria-describedby')).toBe('schedule-next_takeoff_time-error');
        expect(container.querySelector('#schedule-next_takeoff_time-error')!.textContent).toBe('Bad next.');
        act(() => root.render(<Harness task={makeTask()} />));
        expect(input('first_takeoff_time').getAttribute('aria-describedby')).toBeNull();
    });

    it('reports an edited field so its stale server error can be cleared', () => {
        const onFieldChange = vi.fn();
        act(() => root.render(<Harness task={makeTask()} onFieldChange={onFieldChange} />));

        act(() => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input('minutes_for_tracker_switch'), '30');
            input('minutes_for_tracker_switch').dispatchEvent(new Event('input', { bubbles: true }));
        });

        expect(onFieldChange).toHaveBeenCalledWith('minutes_for_tracker_switch');
    });
});
