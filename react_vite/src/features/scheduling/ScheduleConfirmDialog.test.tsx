// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ScheduleConfirmDialog, { PendingRun, SchedulePlan } from './ScheduleConfirmDialog';
import { checkThenRun, confirmRun } from './scheduleRun';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const plan = (overrides: Partial<SchedulePlan> = {}): SchedulePlan => ({
    deletions: [],
    retimed: [],
    created: [],
    kept_self_booked: [],
    fingerprint: 'abc123',
    needs_confirmation: false,
    ...overrides,
});

const deletion = (id: number, number: number, label: string) => ({
    contestant: id,
    label,
    contestant_number: number,
    takeoff_time: '2026-12-20T10:00:00Z',
    reason: 'team_unticked',
    reason_text: 'the team is not ticked',
});

const pendingRun = (overrides: Partial<SchedulePlan> = {}): PendingRun => ({
    formData: { contest_teams: [] },
    plan: plan({ needs_confirmation: true, ...overrides }),
    notes: [],
    warnings: ['Late flight'],
});

describe('ScheduleConfirmDialog', () => {
    let container: HTMLDivElement;
    let root: Root;

    beforeEach(() => {
        // jsdom has no modal dialogs
        HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
            this.setAttribute('open', '');
        };
        HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
            this.removeAttribute('open');
        };
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
    });

    const render = (pending: PendingRun | null, onConfirm = vi.fn(), onCancel = vi.fn(), busy = false) => {
        act(() =>
            root.render(<ScheduleConfirmDialog pending={pending} timeZone="UTC" busy={busy} onConfirm={onConfirm} onCancel={onCancel} />)
        );
        return { onConfirm, onCancel };
    };

    it('lists what will be deleted first and prominently, with the reason', () => {
        render(
            pendingRun({
                deletions: [deletion(1, 3, 'Anna Able'), deletion(2, 4, 'Bo Baker')],
                retimed: [{ contestant: 5, label: 'Cy Carter', contestant_number: 5, old_takeoff_time: '2026-12-20T10:00:00Z', new_takeoff_time: '2026-12-20T10:30:00Z' }],
            })
        );

        const text = container.textContent ?? '';
        const deletions = container.querySelector('[data-testid="schedule-confirm-deletions"]')!;
        expect(deletions.className).toContain('alert-error');
        expect(deletions.textContent).toContain('2 flights will be DELETED');
        expect(deletions.textContent).toContain('#3 Anna Able');
        expect(deletions.textContent).toContain('the team is not ticked');
        expect(text.indexOf('DELETED')).toBeLessThan(text.indexOf('new take-off time'));
        expect(container.querySelector('[data-testid="schedule-confirm-retimed"]')!.textContent).toContain('Cy Carter');
        expect(text).toContain('Late flight');
    });

    it('offers Delete and schedule when something is deleted, and just Schedule otherwise', () => {
        render(pendingRun({ deletions: [deletion(1, 3, 'Anna Able')] }));
        const buttons = Array.from(container.querySelectorAll('button'));
        expect(buttons.map(b => b.textContent)).toContain('Delete 1 flight and schedule');

        render(pendingRun({ retimed: [{ contestant: 5, label: 'Cy', contestant_number: 5, old_takeoff_time: '2026-12-20T10:00:00Z', new_takeoff_time: '2026-12-20T10:30:00Z' }] }));
        expect(Array.from(container.querySelectorAll('button')).map(b => b.textContent)).toContain('Schedule');
        expect(container.querySelector('[data-testid="schedule-confirm-deletions"]')).toBeNull();
    });

    it('calls onConfirm and onCancel from its buttons', () => {
        const { onConfirm, onCancel } = render(pendingRun({ deletions: [deletion(1, 3, 'Anna Able')] }));
        const button = (label: string) => Array.from(container.querySelectorAll('button')).find(b => b.textContent === label)!;
        act(() => button('Cancel').click());
        expect(onCancel).toHaveBeenCalledTimes(1);
        act(() => button('Delete 1 flight and schedule').click());
        expect(onConfirm).toHaveBeenCalledTimes(1);
    });

    it('is named by its heading', () => {
        render(pendingRun({ deletions: [deletion(1, 3, 'Anna Able')] }));
        const dialog = container.querySelector('dialog')!;
        const heading = container.querySelector(`#${dialog.getAttribute('aria-labelledby')}`)!;
        expect(heading.textContent).toBe('Check what this run does');
    });

    it('is not closed by Escape while the run is being made, and is before that', () => {
        const { onCancel } = render(pendingRun({ deletions: [deletion(1, 3, 'Anna Able')] }), vi.fn(), vi.fn(), true);
        const dialog = container.querySelector('dialog')!;
        const busyEvent = new Event('cancel', { cancelable: true });
        act(() => {
            dialog.dispatchEvent(busyEvent);
        });
        expect(onCancel).not.toHaveBeenCalled();
        expect(busyEvent.defaultPrevented).toBe(true);

        const { onCancel: onCancelIdle } = render(pendingRun({ deletions: [deletion(1, 3, 'Anna Able')] }));
        act(() => {
            container.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));
        });
        expect(onCancelIdle).toHaveBeenCalledTimes(1);
    });

    it('says which flights have flown and are left alone', () => {
        render(
            pendingRun({
                deletions: [deletion(1, 3, 'Anna Able')],
                kept_flown: [{ contestant: 8, label: 'Ed Eden (#8)', takeoff_time: '2026-12-20T09:00:00Z' }],
            })
        );
        expect(container.querySelector('[data-testid="schedule-confirm-flown"]')!.textContent).toContain('Ed Eden (#8)');
    });

    it('says which flights the pilots booked are kept', () => {
        render(pendingRun({ kept_self_booked: [{ contestant: 9, label: 'Di Dunn (#9)', takeoff_time: '2026-12-20T11:00:00Z' }] }));
        expect(container.querySelector('[data-testid="schedule-confirm-kept"]')!.textContent).toContain('Di Dunn (#9)');
    });

    it('shows both times to the second when either is not on a whole minute', () => {
        render(
            pendingRun({
                retimed: [{ contestant: 5, label: 'Cy', contestant_number: 5, old_takeoff_time: '2026-12-20T10:00:50Z', new_takeoff_time: '2026-12-20T10:00:00Z' }],
            }),
        );
        const text = container.querySelector('[data-testid="schedule-confirm-retimed"]')!.textContent!;
        expect(text).toMatch(/10:00:50/);
        expect(text).toMatch(/10:00:00/);
    });

    it('shows the UTC offset of both times when the clocks changed between them', () => {
        act(() =>
            root.render(
                <ScheduleConfirmDialog
                    pending={pendingRun({
                        retimed: [{ contestant: 5, label: 'Cy', contestant_number: 5, old_takeoff_time: '2026-10-25T00:30:00Z', new_takeoff_time: '2026-10-25T01:30:00Z' }],
                    })}
                    timeZone="Europe/Oslo"
                    busy={false}
                    onConfirm={vi.fn()}
                    onCancel={vi.fn()}
                />,
            ),
        );
        const text = container.querySelector('[data-testid="schedule-confirm-retimed"]')!.textContent!;
        expect(text).toMatch(/GMT\+2/);
        expect(text).toMatch(/GMT\+1/);
    });

    it('shows a warning that contains markup as text, never as markup', () => {
        const dangerous = '<img src=x onerror=alert(1)> Pilot (#1)';
        render({ ...pendingRun({ retimed: [] }), warnings: [dangerous] });
        expect(container.querySelector('img')).toBeNull();
        expect(container.textContent).toContain(dangerous);
    });

    it('keeps whole minutes as minutes', () => {
        render(
            pendingRun({
                retimed: [{ contestant: 5, label: 'Cy', contestant_number: 5, old_takeoff_time: '2026-12-20T10:00:00Z', new_takeoff_time: '2026-12-20T10:30:00Z' }],
            }),
        );
        expect(container.querySelector('[data-testid="schedule-confirm-retimed"]')!.textContent).not.toMatch(/10:30:00/);
    });
});

describe('checkThenRun', () => {
    it('checks first, hands a run that deletes back for confirmation, and writes nothing yet', async () => {
        const call = vi.fn().mockResolvedValue({ plan: plan({ needs_confirmation: true, deletions: [deletion(1, 3, 'Anna Able')] }), notes: [], warnings: [] });

        const checked = await checkThenRun(call, { contest_teams: [] });

        expect(call).toHaveBeenCalledTimes(1);
        expect(call.mock.calls[0][0]).toMatchObject({ dry_run: true, contest_teams: [] });
        expect(checked.pending?.plan.fingerprint).toBe('abc123');
        expect(checked.result).toBeUndefined();
    });

    it('makes a run that only creates flights at once, with the fingerprint of what was checked', async () => {
        const call = vi
            .fn()
            .mockResolvedValueOnce({ plan: plan({ created: [{ contest_team: 1, label: 'Anna (new flight)', new_takeoff_time: '2026-12-20T10:00:00Z' }] }) })
            .mockResolvedValueOnce({ status: 'success', plan: plan() });

        const checked = await checkThenRun(call, { contest_teams: [1] });

        expect(call).toHaveBeenCalledTimes(2);
        expect(call.mock.calls[1][0]).toMatchObject({ fingerprint: 'abc123', contest_teams: [1] });
        expect(call.mock.calls[1][0].dry_run).toBeUndefined();
        expect(checked.result.status).toBe('success');
    });

    it('sends the confirmed fingerprint with the real run', async () => {
        const call = vi.fn().mockResolvedValue({ status: 'success' });
        await confirmRun(call, pendingRun({ fingerprint: 'f00d' }));
        expect(call).toHaveBeenCalledWith({ contest_teams: [], fingerprint: 'f00d' });
    });
});
