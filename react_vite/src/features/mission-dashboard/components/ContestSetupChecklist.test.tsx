// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { schedulingStep } from './schedulingStep';

vi.mock('../../../urls', () => ({
    generatePath: (name: string, params: Record<string, number>) => `/${name}/${params.contestId}/${params.navigationTaskId}`,
}));

import ContestSetupChecklist from './ContestSetupChecklist';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const task = (pk: number, name: string, flights = 0) => ({ pk, name, contestant_count: flights, flown_contestants_count: 0 });

describe('schedulingStep', () => {
    it('is done as soon as one task has a flight, and names the tasks that have none', () => {
        const step = schedulingStep([task(1, 'A', 3), task(2, 'B'), task(3, 'C')]);
        expect(step.done).toBe(true);
        expect(step.withoutFlights.map((t) => t.name)).toEqual(['B', 'C']);
    });

    it('is not done while no task has a flight', () => {
        expect(schedulingStep([task(1, 'A'), task(2, 'B')]).done).toBe(false);
        expect(schedulingStep([]).done).toBe(false);
    });

    it('counts a task whose flights have flown', () => {
        expect(schedulingStep([{ pk: 1, name: 'A', contestant_count: 0, flown_contestants_count: 2 }]).done).toBe(true);
    });
});

describe('ContestSetupChecklist: the scheduling step', () => {
    let container: HTMLDivElement;
    let root: Root;

    beforeEach(() => {
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
    });

    const render = (tasks: any[]) =>
        act(() =>
            root.render(
                <MemoryRouter>
                    <ContestSetupChecklist
                        contest={{ id: 9, is_public: false, navigationtask_set: tasks } as any}
                        teamCount={2}
                        onAddTask={() => {}}
                        onAddTeam={() => {}}
                        onOpenSettings={() => {}}
                    />
                </MemoryRouter>,
            ),
        );

    const links = () => Array.from(container.querySelectorAll('a')).map((a) => `${a.textContent}|${a.getAttribute('href')}`);

    it('links to the scheduling of each task, not only the first, when none has flights', () => {
        render([task(1, 'Task A'), task(2, 'Task B')]);
        expect(links()).toContain('Schedule Task A|/CONTESTANT_SCHEDULING/9/1');
        expect(links()).toContain('Schedule Task B|/CONTESTANT_SCHEDULING/9/2');
    });

    it('keeps "Open scheduling" for a contest with one task', () => {
        render([task(1, 'Only')]);
        expect(links()).toContain('Open scheduling|/CONTESTANT_SCHEDULING/9/1');
    });

    it('is done once a task has flights but says which tasks have none, with a link to each', () => {
        render([task(1, 'Task A', 4), task(2, 'Task B')]);
        const note = container.querySelector('[data-testid="note-schedule"]')!;
        expect(note.textContent).toContain('No flights yet in Task B');
        expect(links()).toContain('Schedule Task B|/CONTESTANT_SCHEDULING/9/2');
        expect(links().some((l) => l.startsWith('Schedule Task A'))).toBe(false);
    });
});
