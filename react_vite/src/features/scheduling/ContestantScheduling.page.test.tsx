// @vitest-environment jsdom
//
// The scheduling page as a whole, with the network and the timeline (vis-timeline does not run in jsdom) replaced: what a
// visitor without permission sees, what a landing task says, what a dragged flight offers (Undo, warnings), and the CSV file.
(globalThis as any).process.env.TZ = 'America/Los_Angeles';

import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    fetchContestTeams: vi.fn(),
    fetchNavigationTask: vi.fn(),
    fetchScheduleCapacityPreview: vi.fn(),
    scheduleContestants: vi.fn(),
    updateContestant: vi.fn(),
    fetchContestant: vi.fn(),
    deleteContestant: vi.fn(),
    checkFlightRules: vi.fn(),
}));
vi.mock('./api', async () => ({ ...(await vi.importActual<any>('./api')), ...api }));
vi.mock('../../urls', () => ({
    reverse: (name: string) => `/api/${name}/`,
    generatePath: (name: string) => `/${name}`,
}));
vi.mock('../route-editor/components/basicComponents', () => ({ Loading: () => <div>loading</div> }));
const toast = vi.hoisted(() => ({ showToast: vi.fn(), ToastContainer: () => null, toasts: [], removeToast: vi.fn() }));
vi.mock('../competition-map/hooks/useToast', () => ({ useToast: () => toast }));
// vis-timeline needs a real browser: the stand-in drags flight 1 by ten minutes when its button is pressed
vi.mock('./Timeline', () => ({
    default: (props: any) => (
        <button
            data-testid="drag"
            onClick={() => {
                const from = {
                    tracker_start_time: '2026-12-20T07:45:00.000Z',
                    takeoff_time: '2026-12-20T08:00:00.000Z',
                    finished_by_time: '2026-12-20T09:30:00.000Z',
                };
                const to = {
                    tracker_start_time: '2026-12-20T07:55:00.000Z',
                    takeoff_time: '2026-12-20T08:10:00.000Z',
                    finished_by_time: '2026-12-20T09:40:00.000Z',
                };
                props.onUpdate(1, to, { from, to });
            }}
        >
            drag
        </button>
    ),
}));

import ContestantScheduling from './ContestantScheduling';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const flight = {
    id: 1,
    contestant_number: 1,
    adaptive_start: false,
    takeoff_time: '2026-12-20T08:00:00Z',
    tracker_start_time: '2026-12-20T07:45:00Z',
    finished_by_time: '2026-12-20T09:30:00Z',
    minutes_to_starting_point: 5,
    air_speed: 90,
    schedule_locked: false,
    tracking_device: 'pilot_app',
    team: {
        id: 7,
        crew: { member1: { first_name: 'Anna', last_name: 'Pilot' }, member2: { first_name: 'Bo', last_name: 'Navigator' } },
        aeroplane: { registration: 'LN-ABC', type: 'C172' },
    },
};

const task = (overrides: Record<string, unknown> = {}) => ({
    id: 2,
    name: 'Task A',
    contest_name: 'Spring Cup',
    time_zone: 'Europe/Oslo',
    start_time: '2026-12-20T07:30:00Z',
    finish_time: '2026-12-20T14:00:00Z',
    planning_time: 45,
    user_has_change_permission: true,
    scorecard: { task_type: ['precision'] },
    contestant_set: [flight],
    ...overrides,
});

describe('the scheduling page', () => {
    let container: HTMLDivElement;
    let root: Root;

    beforeEach(() => {
        // The page reads the clock (the default take-off time, "is in the past" after a drag): fixed, the day before the task
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-12-19T12:00:00Z'));
        Object.values(api).forEach((mock) => mock.mockReset());
        api.fetchContestTeams.mockResolvedValue([{ id: 5, team: flight.team }]);
        api.fetchNavigationTask.mockResolvedValue(task());
        api.fetchScheduleCapacityPreview.mockResolvedValue({});
        api.checkFlightRules.mockResolvedValue({ conflicts: [] });
        api.updateContestant.mockImplementation(async (_c: number, _t: number, id: number, updates: any) => ({ ...flight, id, ...updates }));
        (document as any).configuration = { isAuthenticated: true, STATIC_FILE_LOCATION: '/static/' };
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
        vi.restoreAllMocks();
        vi.useRealTimers();
    });

    const render = async () => {
        await act(async () => {
            root.render(
                <MemoryRouter initialEntries={['/contests/1/tasks/2/scheduling']}>
                    <Routes>
                        <Route path="/contests/:contestId/tasks/:navigationTaskId/scheduling" element={<ContestantScheduling />} />
                    </Routes>
                </MemoryRouter>,
            );
        });
        await act(async () => {});
    };

    it('loads the teams with their team in one request and the task in another', async () => {
        await render();
        expect(api.fetchContestTeams).toHaveBeenCalledTimes(1);
        expect(api.fetchNavigationTask).toHaveBeenCalledTimes(1);
        expect(container.textContent).toContain('Schedule Contestants: Task A');
        expect(container.textContent).toContain('Run Scheduler');
        // The window is read in the contest's zone, not the browser's
        expect(container.textContent).toContain('2026-12-20 08:30 - 2026-12-20 15:00 (Europe/Oslo)');
    });

    it('wraps the title and the buttons so that a phone shows them all', async () => {
        await render();
        const header = container.querySelector('#scheduling-header') as HTMLElement;
        expect(header.className).toContain('flex-wrap');
        expect(header.textContent).toContain('Download CSV');
        expect(header.textContent).toContain('Print start list');
    });

    it('asks a visitor who is signed out to sign in, instead of showing the form', async () => {
        (document as any).configuration = { isAuthenticated: false, STATIC_FILE_LOCATION: '/static/' };
        api.fetchContestTeams.mockRejectedValue(new (await vi.importActual<any>('./api')).ApiAccessError(403, 'no'));
        await render();
        expect(container.querySelector('[data-testid="access-sign-in"]')).not.toBeNull();
        expect(container.textContent).toContain('Sign in');
        expect(container.textContent).not.toContain('Run Scheduler');
        expect(container.textContent).not.toContain('Invalid Date');
    });

    it('tells a signed-in user without permission, from what the task says about the user', async () => {
        api.fetchNavigationTask.mockResolvedValue(task({ user_has_change_permission: false }));
        await render();
        expect(container.querySelector('[data-testid="access-forbidden"]')).not.toBeNull();
        expect(container.textContent).toContain('permission to change the contest');
        expect(container.textContent).not.toContain('Run Scheduler');
    });

    it('tells a signed-in user whose requests are refused with 403', async () => {
        api.fetchContestTeams.mockRejectedValue(new (await vi.importActual<any>('./api')).ApiAccessError(403, 'no'));
        await render();
        expect(container.querySelector('[data-testid="access-forbidden"]')).not.toBeNull();
    });

    it('says plainly that the intervals do not apply to a landing task, which is run as before', async () => {
        api.fetchNavigationTask.mockResolvedValue(task({ scorecard: { task_type: ['landing'] } }));
        await render();
        expect(container.querySelector('[data-testid="landing-note"]')?.textContent).toContain('do not apply to a landing task');
        expect(container.querySelector('#schedule-minutes_between_contestants_at_start')).not.toBeNull();
        // The option for flights pilots booked has no effect on a landing task and is not offered
        expect(container.querySelector('#schedule-include_self_booked')).toBeNull();
        expect(container.querySelector('#schedule-next_takeoff_time')).not.toBeNull();
    });

    it('shows the intervals of an ordinary task', async () => {
        await render();
        expect(container.querySelector('[data-testid="landing-note"]')).toBeNull();
        expect(container.querySelector('#schedule-minutes_between_contestants_at_start')).not.toBeNull();
    });

    it('offers Undo after a drag and puts the flight back through the same save', async () => {
        await render();
        await act(async () => {
            (container.querySelector('[data-testid="drag"]') as HTMLElement).click();
        });
        await act(async () => {});
        const toast = container.querySelector('[data-testid="undo-toast"]') as HTMLElement;
        expect(toast.textContent).toContain('Moved #1 Pilot from 09:00 to 09:10 (Europe/Oslo)');
        expect(api.updateContestant).toHaveBeenCalledTimes(1);

        await act(async () => {
            (Array.from(toast.querySelectorAll('button')).find((b) => b.textContent === 'Undo') as HTMLElement).click();
        });
        await act(async () => {});
        expect(api.updateContestant).toHaveBeenCalledTimes(2);
        expect(api.updateContestant.mock.calls[1][3]).toEqual({
            tracker_start_time: '2026-12-20T07:45:00.000Z',
            takeoff_time: '2026-12-20T08:00:00.000Z',
            finished_by_time: '2026-12-20T09:30:00.000Z',
        });
        expect(container.querySelector('[data-testid="undo-toast"]')).toBeNull();
    });

    it('warns, without blocking, about what the scheduler rules say of the moved flight', async () => {
        api.checkFlightRules.mockResolvedValue({
            conflicts: [{ contestants: [1, 2], message: 'Anna Pilot (#1) and Cy Other (#2) take off 2 minutes apart; the start interval is 5 minutes.' }],
        });
        await render();
        await act(async () => {
            (container.querySelector('[data-testid="drag"]') as HTMLElement).click();
        });
        await act(async () => {});
        expect(api.checkFlightRules).toHaveBeenCalledWith(1, 2, expect.any(Object), 1);
        const panel = container.querySelector('[data-testid="schedule-feedback"]');
        expect(panel?.textContent).toContain('the start interval is 5 minutes');
        expect(panel?.textContent).toContain('please check');
    });

    it('drops the answer of a rules check when Undo was pressed meanwhile', async () => {
        let answer: (value: any) => void = () => undefined;
        api.checkFlightRules.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
        await render();
        await act(async () => {
            (container.querySelector('[data-testid="drag"]') as HTMLElement).click();
        });
        await act(async () => {});
        const toast = container.querySelector('[data-testid="undo-toast"]') as HTMLElement;
        await act(async () => {
            (Array.from(toast.querySelectorAll('button')).find((b) => b.textContent === 'Undo') as HTMLElement).click();
        });
        await act(async () => {
            answer({ conflicts: [{ contestants: [1, 2], message: 'Stale clash of the undone move.' }] });
        });
        await act(async () => {});
        expect(container.textContent).not.toContain('Stale clash of the undone move.');
        expect(container.querySelector('[data-testid="schedule-feedback"]')).toBeNull();
    });

    it('drops the answer of an older move when a newer one has been made', async () => {
        const answers: ((value: any) => void)[] = [];
        api.checkFlightRules.mockImplementation(() => new Promise((resolve) => { answers.push(resolve); }));
        await render();
        for (let i = 0; i < 2; i++) {
            await act(async () => {
                (container.querySelector('[data-testid="drag"]') as HTMLElement).click();
            });
            await act(async () => {});
        }
        expect(answers).toHaveLength(2);
        await act(async () => {
            answers[1]({ conflicts: [{ contestants: [1, 2], message: 'Clash of the newer move.' }] });
        });
        await act(async () => {
            answers[0]({ conflicts: [] });
        });
        await act(async () => {});
        expect(container.textContent).toContain('Clash of the newer move.');
    });

    it('says so when the rules could not be checked', async () => {
        api.checkFlightRules.mockRejectedValue(new Error('boom'));
        await render();
        await act(async () => {
            (container.querySelector('[data-testid="drag"]') as HTMLElement).click();
        });
        await act(async () => {});
        expect(container.querySelector('[data-testid="schedule-feedback"]')?.textContent).toContain('could not be checked');
    });

    it('downloads the start list as a CSV file with a byte order mark and a safe name', async () => {
        await render();
        let blob: Blob | null = null;
        (URL as any).createObjectURL = vi.fn((b: Blob) => {
            blob = b;
            return 'blob:x';
        });
        (URL as any).revokeObjectURL = vi.fn();
        const clicked: string[] = [];
        vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
            clicked.push(this.download);
        });
        const button = Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.includes('Download CSV')) as HTMLElement;
        await act(async () => {
            button.click();
        });
        expect(clicked).toEqual(['start-list-spring-cup-task-a-2026-12-20.csv']);
        const bytes = new Uint8Array(
            await new Promise<ArrayBuffer>((resolve) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result as ArrayBuffer);
                reader.readAsArrayBuffer(blob!);
            }),
        );
        expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
        const text = new TextDecoder().decode(bytes);
        expect(text).toContain('Anna Pilot');
        expect(text).toContain('2026-12-20T09:00:00+01:00');
    });
});
