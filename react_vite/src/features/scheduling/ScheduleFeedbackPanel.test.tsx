// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ScheduleFeedbackPanel from './ScheduleFeedbackPanel';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

describe('ScheduleFeedbackPanel', () => {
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

    it('groups all warnings of a run in one list', () => {
        act(() =>
            root.render(
                <ScheduleFeedbackPanel
                    feedback={{ kind: 'result', warnings: ['First clash.', 'Second clash.', 'Third clash.'], notes: ['A neutral note.'] }}
                    onDismiss={() => {}}
                />,
            ),
        );

        expect(container.querySelectorAll('[data-testid="schedule-feedback"]')).toHaveLength(1);
        const items = Array.from(container.querySelectorAll('li')).map((li) => li.textContent);
        expect(items).toEqual(['First clash.', 'Second clash.', 'Third clash.', 'A neutral note.']);
    });

    it('can be dismissed', () => {
        const onDismiss = vi.fn();
        act(() => root.render(<ScheduleFeedbackPanel feedback={{ kind: 'result', warnings: ['Look at this.'] }} onDismiss={onDismiss} />));

        act(() => container.querySelector<HTMLButtonElement>('button[aria-label="Dismiss"]')!.click());

        expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    it('lists the reasons of a refusal as errors', () => {
        act(() => root.render(<ScheduleFeedbackPanel feedback={{ kind: 'error', messages: ['Reason one.', 'Reason two.'] }} onDismiss={() => {}} />));

        expect(container.querySelector('.alert-error')).not.toBeNull();
        expect(container.textContent).toContain('Reason one.');
        expect(container.textContent).toContain('Reason two.');
    });

    it('shows nothing for a clean run', () => {
        act(() => root.render(<ScheduleFeedbackPanel feedback={{ kind: 'result', warnings: [], notes: [] }} onDismiss={() => {}} />));

        expect(container.innerHTML).toBe('');
    });
});
