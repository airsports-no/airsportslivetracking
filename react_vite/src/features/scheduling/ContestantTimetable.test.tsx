// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../../urls', () => ({ generatePath: (name: string) => `/${name}` }));

import ContestantTimetable from './ContestantTimetable';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const flight = (id: number, takeoff: string) => ({
    id,
    contestant_number: id,
    adaptive_start: false,
    takeoff_time: takeoff,
    tracker_start_time: takeoff,
    finished_by_time: takeoff,
    minutes_to_starting_point: 5,
    air_speed: 90,
    tracking_device: 'device',
    tracker_device_id: '1',
    team: { crew: { member1: { first_name: 'Anna', last_name: 'Pilot' } }, aeroplane: { registration: 'LN-A' } },
});

const render = async (flights: any[]) => {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
        root.render(
            <ContestantTimetable
                navigationTask={{
                    name: 'Task A',
                    time_zone: 'UTC',
                    // The task spans the 20th to the 22nd; the flights are on one day
                    start_time: '2026-12-20T08:00:00Z',
                    finish_time: '2026-12-22T08:00:00Z',
                    contestant_set: flights,
                }}
            />,
        );
    });
    return { container, unmount: () => act(() => root.unmount()) };
};

describe('the timetable', () => {
    it('shows the date of a one-day list on screen, without a date column', async () => {
        const { container, unmount } = await render([flight(1, '2026-12-21T09:00:00Z'), flight(2, '2026-12-21T10:00:00Z')]);
        expect(container.querySelector('[data-testid="timetable-date"]')?.textContent).toBe('2026-12-21');
        expect(Array.from(container.querySelectorAll('th')).map((th) => th.textContent)).not.toContain('Date');
        unmount();
    });

    it('has the date column and no separate caption for a list on more than one day', async () => {
        const { container, unmount } = await render([flight(1, '2026-12-21T09:00:00Z'), flight(2, '2026-12-22T09:00:00Z')]);
        expect(container.querySelector('[data-testid="timetable-date"]')).toBeNull();
        expect(Array.from(container.querySelectorAll('th')).map((th) => th.textContent)).toContain('Date');
        unmount();
    });
});
