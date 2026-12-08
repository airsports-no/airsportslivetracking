// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const api = vi.hoisted(() => ({
    scheduleContestants: vi.fn(),
}));

vi.mock('./api', () => ({
    ScheduleApiError: class extends Error {},
    ApiAccessError: class extends Error {},
    checkFlightRules: vi.fn().mockResolvedValue([]),
    fetchContestTeams: vi.fn().mockResolvedValue([]),
    fetchNavigationTask: vi.fn().mockResolvedValue({ name: 'Task', contestant_set: [], time_zone: 'UTC', start_time: '2026-12-20T09:00:00Z', finish_time: '2026-12-20T20:00:00Z' }),
    fetchScheduleCapacityPreview: vi.fn().mockResolvedValue(null),
    scheduleContestants: api.scheduleContestants,
    updateContestant: vi.fn(),
    fetchContestant: vi.fn(),
    deleteContestant: vi.fn(),
}));
vi.mock('./SchedulingForm', () => ({
    default: ({ onSubmit }: any) => (
        <button data-testid="run" onClick={() => onSubmit({ contest_teams: [1] })}>
            run
        </button>
    ),
}));
vi.mock('../route-editor/components/basicComponents', () => ({ Loading: () => <div>loading</div> }));
vi.mock('./Timeline', () => ({ default: () => null }));
vi.mock('./ContestantTimetable', () => ({ default: () => null }));

import ContestantScheduling from './ContestantScheduling';

const plan = {
    deletions: [
        { contestant: 1, label: 'Anna Able (#1)', contestant_number: 1, takeoff_time: '2026-12-20T10:00:00Z', reason: 'team_unticked', reason_text: 'the team is not ticked' },
    ],
    retimed: [],
    created: [],
    kept_self_booked: [],
    kept_flown: [],
    fingerprint: 'f1',
    needs_confirmation: true,
};

const router: { go?: (path: string) => void } = {};
const Navigator = () => {
    const navigate = useNavigate();
    React.useEffect(() => {
        router.go = (path) => navigate(path);
    }, [navigate]);
    return null;
};

describe('the scheduling page when the task changes', () => {
    let container: HTMLDivElement;
    let root: Root;

    beforeEach(() => {
        HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
            this.setAttribute('open', '');
        };
        HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
            this.removeAttribute('open');
        };
        api.scheduleContestants.mockReset();
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
    });

    const flush = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });

    const open = async () => {
        act(() =>
            root.render(
                <MemoryRouter initialEntries={['/contests/1/tasks/1/schedule']}>
                    <Navigator />
                    <Routes>
                        <Route path="/contests/:contestId/tasks/:navigationTaskId/schedule" element={<ContestantScheduling />} />
                    </Routes>
                </MemoryRouter>,
            ),
        );
        await flush();
        await flush();
    };

    const pressRun = async () => {
        act(() => {
            (container.querySelector('[data-testid="run"]') as HTMLButtonElement).click();
        });
        await flush();
    };

    it('drops a run waiting for confirmation when another task is opened', async () => {
        api.scheduleContestants.mockResolvedValue({ plan, notes: [], warnings: [] });
        await open();
        await pressRun();
        expect(container.textContent).toContain('Anna Able');

        act(() => router.go!('/contests/1/tasks/2/schedule'));
        await flush();
        await flush();

        expect(container.textContent).not.toContain('Anna Able');
    });

    it('ignores the answer of a check that was asked for on the previous task', async () => {
        let answer: (value: any) => void = () => undefined;
        api.scheduleContestants.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
        await open();
        await pressRun();

        act(() => router.go!('/contests/1/tasks/2/schedule'));
        await flush();
        await flush();
        await act(async () => {
            answer({ plan, notes: [], warnings: [] });
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        expect(container.textContent).not.toContain('Anna Able');
        // and nothing was sent to the other task: the one call was the check of the first
        expect(api.scheduleContestants).toHaveBeenCalledTimes(1);
    });
});
