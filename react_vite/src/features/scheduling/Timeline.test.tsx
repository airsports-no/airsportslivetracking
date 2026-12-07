// @vitest-environment jsdom
//
// The timeline component with vis-timeline replaced by a stand-in (the real one needs a browser): the zone it is given, the
// buttons beside it, the keyboard, and what a drag hands to the page.
(globalThis as any).process.env.TZ = 'America/Los_Angeles';

import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const vis = vi.hoisted(() => {
    const state: { instances: any[]; lastOptions: any } = { instances: [], lastOptions: null };
    class FakeTimeline {
        handlers: Record<string, (p: any) => void> = {};
        selection: number[] = [];
        constructor(_container: HTMLElement, public items: any, public groups: any, options: any) {
            state.lastOptions = options;
            state.instances.push(this);
        }
        on(name: string, handler: (p: any) => void) {
            this.handlers[name] = handler;
        }
        destroy() {}
        setOptions() {}
        setWindow() {}
        setSelection(ids: number[]) {
            this.selection = ids;
        }
    }
    const moment: any = (...args: unknown[]) => ({ args });
    return { state, FakeTimeline, moment };
});
vi.mock('vis-timeline/standalone', () => ({ Timeline: vis.FakeTimeline, moment: vis.moment }));
vi.mock('vis-timeline/styles/vis-timeline-graph2d.css', () => ({}));

import Timeline from './Timeline';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const flight = (id: number, takeoff: string, overrides: Record<string, unknown> = {}): any => ({
    id,
    contestant_number: id,
    adaptive_start: false,
    takeoff_time: takeoff,
    tracker_start_time: new Date(new Date(takeoff).getTime() - 15 * 60000).toISOString(),
    finished_by_time: new Date(new Date(takeoff).getTime() + 90 * 60000).toISOString(),
    landing_time: null,
    schedule_locked: false,
    air_speed: 90,
    team: {
        crew: { member1: { first_name: 'Anna', last_name: `Pilot${id}` } },
        aeroplane: { registration: 'LN-ABC' },
    },
    ...overrides,
});

const task = (flights: any[]) => ({
    time_zone: 'Europe/Oslo',
    start_time: '2026-12-20T07:30:00Z',
    finish_time: '2026-12-20T14:00:00Z',
    contestant_set: flights,
});

describe('Timeline', () => {
    let container: HTMLDivElement;
    let root: Root;
    const onUpdate = vi.fn();
    const onToggleLock = vi.fn();
    const onDelete = vi.fn();

    beforeEach(() => {
        vis.state.instances.length = 0;
        [onUpdate, onToggleLock, onDelete].forEach((mock) => mock.mockReset());
        onUpdate.mockResolvedValue(true);
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
        vi.restoreAllMocks();
    });

    const render = async (flights: any[]) => {
        await act(async () => {
            root.render(
                <Timeline
                    navigationTask={task(flights)}
                    firstTakeoffTime={new Date('2026-12-20T08:00:00Z')}
                    onUpdate={onUpdate}
                    onToggleLock={onToggleLock}
                    onDelete={onDelete}
                />,
            );
        });
        return vis.state.instances[vis.state.instances.length - 1];
    };

    const select = async (timeline: any, id: number) => {
        await act(async () => {
            timeline.handlers.select({ items: [id] });
        });
    };

    const button = (name: string) => Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.trim() === name) as HTMLButtonElement;

    it('names the zone the axis is in, the contest zone and not the browser zone', async () => {
        await render([flight(1, '2026-12-20T08:00:00Z')]);
        const label = container.querySelector('[data-testid="timeline-zone"]')!.textContent!;
        expect(label).toContain('Europe/Oslo');
        expect(label).toContain('UTC+01:00');
        expect(label).not.toContain('Los_Angeles');
    });

    it('gives vis-timeline a moment of the zone, whole-minute snapping and stacking', async () => {
        await render([flight(1, '2026-12-20T08:00:00Z')]);
        const options = vis.state.lastOptions;
        expect(typeof options.moment).toBe('function');
        expect(options.stack).toBe(true);
        expect(options.snap(new Date('2026-12-20T08:00:29Z')).toISOString()).toBe('2026-12-20T08:00:00.000Z');
        expect(options.snap(new Date('2026-12-20T08:00:31Z')).toISOString()).toBe('2026-12-20T08:01:00.000Z');
    });

    it('writes the number and a short name on the bar and the whole crew in the tooltip, in the contest zone', async () => {
        const timeline = await render([flight(7, '2026-12-20T08:00:00Z')]);
        const item = timeline.items.get(7);
        expect(item.content).toBe('#7 Pilot7');
        expect(item.title).toContain('Take-off 09:00');
    });

    it('has Lock and Delete buttons that wait for a selected flight', async () => {
        const timeline = await render([flight(1, '2026-12-20T08:00:00Z')]);
        expect(button('Lock').disabled).toBe(true);
        expect(button('Delete').disabled).toBe(true);
        await select(timeline, 1);
        expect(button('Lock').disabled).toBe(false);
        expect(container.textContent).toContain('Selected: #1 Pilot1');
    });

    it('locks and unlocks the selected flight with the button', async () => {
        const timeline = await render([flight(1, '2026-12-20T08:00:00Z'), flight(2, '2026-12-20T09:00:00Z', { schedule_locked: true })]);
        await select(timeline, 1);
        await act(async () => button('Lock').click());
        expect(onToggleLock).toHaveBeenCalledWith(1, false);
        await select(timeline, 2);
        expect(button('Unlock')).toBeDefined();
        await act(async () => button('Unlock').click());
        expect(onToggleLock).toHaveBeenLastCalledWith(2, true);
    });

    it('asks before deleting and then deletes the selected flight', async () => {
        const timeline = await render([flight(1, '2026-12-20T08:00:00Z')]);
        await select(timeline, 1);
        const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
        // The clock is the one the guard against a double press reads: fixed here, moved on between the two presses
        const clock = vi.spyOn(Date, 'now').mockReturnValue(1_000_000);
        await act(async () => button('Delete').click());
        expect(confirm).toHaveBeenCalledTimes(1);
        expect(confirm.mock.calls[0][0]).toContain('take-off 09:00');
        expect(onDelete).not.toHaveBeenCalled();
        confirm.mockReturnValue(true);
        // (a second press within half a second of an answer is the same key reaching two listeners, and is ignored)
        clock.mockReturnValue(1_005_000);
        await act(async () => button('Delete').click());
        expect(onDelete).toHaveBeenCalledWith(1);
    });

    it('does not offer to delete a locked flight or to touch one that has flown', async () => {
        const timeline = await render([
            flight(1, '2026-12-20T08:00:00Z', { schedule_locked: true }),
            flight(2, '2026-12-20T09:00:00Z', { has_flown: true }),
        ]);
        await select(timeline, 1);
        expect(button('Delete').disabled).toBe(true);
        expect(button('Unlock').disabled).toBe(false);
        await select(timeline, 2);
        expect(button('Delete').disabled).toBe(true);
        expect(button('Unlock').disabled).toBe(true);
    });

    it('can be used from the keyboard: arrows pick a flight, Enter locks it', async () => {
        const timeline = await render([flight(1, '2026-12-20T08:00:00Z'), flight(2, '2026-12-20T09:00:00Z')]);
        const group = container.querySelector('[role="group"]') as HTMLElement;
        expect(group.tabIndex).toBe(0);
        const press = async (key: string) =>
            act(async () => {
                group.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
            });
        await press('ArrowRight');
        expect(timeline.selection).toEqual([1]);
        await press('ArrowRight');
        expect(timeline.selection).toEqual([2]);
        await press('ArrowLeft');
        expect(timeline.selection).toEqual([1]);
        await press('Enter');
        expect(onToggleLock).toHaveBeenCalledWith(1, false);
    });

    it('hands a drag to the page as whole minutes, with the old times for Undo, and keeps the bar only when it was saved', async () => {
        const timeline = await render([flight(1, '2026-12-20T08:00:00Z')]);
        const callback = vi.fn();
        // dropped 10 minutes and 23 seconds later
        vis.state.lastOptions.onMove({ id: 1, start: new Date('2026-12-20T08:10:23Z') }, callback);
        await act(async () => {});
        expect(onUpdate).toHaveBeenCalledTimes(1);
        const [id, saved, move] = onUpdate.mock.calls[0];
        expect(id).toBe(1);
        expect(saved.takeoff_time).toBe('2026-12-20T08:10:00.000Z');
        expect(move.from.takeoff_time).toBe('2026-12-20T08:00:00.000Z');
        expect(move.to).toEqual(saved);
        expect(callback).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }));

        onUpdate.mockResolvedValue(false);
        const rejected = vi.fn();
        vis.state.lastOptions.onMove({ id: 1, start: new Date('2026-12-20T08:20:00Z') }, rejected);
        await act(async () => {});
        expect(rejected).toHaveBeenCalledWith(null);
        expect(timeline).toBeDefined();
    });

    it('does not save a drag that comes back to where it started', async () => {
        await render([flight(1, '2026-12-20T08:00:00Z')]);
        const callback = vi.fn();
        vis.state.lastOptions.onMove({ id: 1, start: new Date('2026-12-20T08:00:20Z') }, callback);
        await act(async () => {});
        expect(onUpdate).not.toHaveBeenCalled();
        expect(callback).toHaveBeenCalledWith(null);
    });
});
