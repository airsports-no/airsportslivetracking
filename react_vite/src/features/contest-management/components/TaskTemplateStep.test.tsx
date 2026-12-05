// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TaskTemplateStep from './TaskTemplateStep';

const api = vi.hoisted(() => ({ fetchTaskTemplates: vi.fn() }));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const template = (value: string, label: string) => ({ value, label }) as any;

describe('TaskTemplateStep group headings', () => {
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
        vi.clearAllMocks();
    });

    const openMenu = async (groups: any[]) => {
        api.fetchTaskTemplates.mockResolvedValue({ groups, no_compatible_task_types_message: null });
        await act(async () => {
            root.render(<TaskTemplateStep value={null} onChange={() => {}} />);
        });
        const input = container.querySelector('input') as HTMLInputElement;
        await act(async () => {
            input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
        });
        return container.textContent ?? '';
    };

    it('shows the API label, not the key', async () => {
        const text = await openMenu([
            { group: 'Legacy', group_label: 'Standard', templates: [template('precision', 'Precision')] },
            { group: 'CIMA', group_label: 'CIMA', templates: [template('cima_a1', '2.A1')] },
        ]);
        expect(text).toContain('Standard');
        expect(text).toContain('CIMA');
        expect(text.toLowerCase()).not.toContain('legacy');
    });

    it('falls back to the label of the key for an older response', async () => {
        const text = await openMenu([{ group: 'Legacy', templates: [template('precision', 'Precision')] }]);
        expect(text).toContain('Standard');
        expect(text.toLowerCase()).not.toContain('legacy');
    });
});
