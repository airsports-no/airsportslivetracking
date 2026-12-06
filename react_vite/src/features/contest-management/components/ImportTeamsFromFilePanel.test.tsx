// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ImportTeamsFromFilePanel from './ImportTeamsFromFilePanel';

const api = vi.hoisted(() => ({
    checkTeamsFile: vi.fn(),
    importTeamsFile: vi.fn(),
    teamsFileTemplateUrl: vi.fn(() => '/template/'),
}));
vi.mock('../teamFileImport', async importOriginal => ({ ...(await importOriginal<object>()), ...api }));

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const row = (n: number, status: string, errors: string[] = []) => ({
    row: n,
    pilot_name: `Pia ${n}`,
    copilot_name: '',
    status,
    errors,
    notices: [],
    plan: status === 'ready' ? { team: 'new', pilot: 'new', aircraft: 'new', club: 'new', copilot: null } : {},
});
const checked = (ready: number, error: number) => ({
    summary: { total: ready + error, ready, imported: 0, already_registered: 0, error },
    file_notices: [],
    fingerprint: 'abc123',
    rows: [
        ...Array.from({ length: ready }, (_, i) => row(i + 2, 'ready')),
        ...Array.from({ length: error }, (_, i) => row(ready + i + 2, 'error', ['Pilot e-mail is missing.'])),
    ],
});

describe('ImportTeamsFromFilePanel', () => {
    let container: HTMLDivElement;
    let root: Root;
    const onImported = vi.fn();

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

    const render = async () => {
        await act(async () => {
            root.render(<ImportTeamsFromFilePanel contestId={5} onImported={onImported} onClose={() => {}} />);
        });
    };
    const buttons = () => Array.from(container.querySelectorAll('button'));
    const button = (label: string) => buttons().find(b => b.textContent?.includes(label)) as HTMLButtonElement;
    const chooseFile = async (name = 'teams.csv') => {
        const input = container.querySelector('input[type=file]') as HTMLInputElement;
        const file = new File(['x'], name, { type: 'text/csv' });
        Object.defineProperty(input, 'files', { value: [file], configurable: true });
        await act(async () => {
            input.dispatchEvent(new Event('change', { bubbles: true }));
        });
        return file;
    };
    const click = async (b: HTMLButtonElement) => {
        await act(async () => {
            b.click();
        });
    };

    it('cannot check or import before a file is chosen', async () => {
        await render();
        expect(button('Check file').disabled).toBe(true);
        expect(button('Import').disabled).toBe(true);
    });

    it('shows the summary and rows after the check and lets the organiser import', async () => {
        api.checkTeamsFile.mockResolvedValue(checked(2, 1));
        await render();
        const file = await chooseFile();
        await click(button('Check file'));

        expect(api.checkTeamsFile).toHaveBeenCalledWith(5, file);
        expect(container.querySelector('[data-testid=check-summary]')?.textContent).toBe('2 teams ready, 1 row needs fixing');
        expect(container.textContent).toContain('Pilot e-mail is missing.');
        expect(button('Import 2 teams').disabled).toBe(false);

        api.importTeamsFile.mockResolvedValue({
            summary: { total: 3, ready: 0, imported: 2, already_registered: 0, error: 1 },
            file_notices: [],
            rows: [row(2, 'imported'), row(3, 'imported'), row(4, 'error', ['Pilot e-mail is missing.'])],
        });
        await click(button('Import 2 teams'));

        expect(api.importTeamsFile).toHaveBeenCalledWith(5, file, 'abc123');
        expect(container.querySelector('[data-testid=import-summary]')?.textContent).toBe('2 teams imported, 1 row skipped');
        expect(container.querySelector('[data-testid=team-file-row-4]')).not.toBeNull();
        expect(container.querySelector('[data-testid=team-file-row-2]')).toBeNull();
        expect(onImported).toHaveBeenCalledWith('2 teams imported, 1 row skipped');
    });

    it('keeps the import disabled when no row is ready', async () => {
        api.checkTeamsFile.mockResolvedValue(checked(0, 2));
        await render();
        await chooseFile();
        await click(button('Check file'));
        expect(container.querySelector('[data-testid=check-summary]')?.textContent).toBe('0 teams ready, 2 rows need fixing');
        expect(button('Import').disabled).toBe(true);
    });

    it('shows the server message when the file is refused', async () => {
        api.checkTeamsFile.mockRejectedValue(new Error('This looks like an Excel file.'));
        await render();
        await chooseFile();
        await click(button('Check file'));
        expect(container.querySelector('[role=alert]')?.textContent).toContain('Excel');
        expect(button('Import').disabled).toBe(true);
    });

    it('discards a check that finishes after another file was chosen', async () => {
        let resolveA: (value: unknown) => void = () => {};
        api.checkTeamsFile.mockReturnValueOnce(new Promise(resolve => (resolveA = resolve)));
        await render();
        await chooseFile('a.csv');
        await click(button('Check file'));
        // While A is being checked the file input and the buttons are locked
        expect((container.querySelector('input[type=file]') as HTMLInputElement).disabled).toBe(true);
        expect(button('Check file').disabled).toBe(true);
        // Force the race anyway (the disabled input is a UI guard only)
        await chooseFile('b.csv');
        await act(async () => {
            resolveA(checked(2, 0));
        });
        expect(container.querySelector('[data-testid=check-summary]')).toBeNull();
        expect(button('Import').disabled).toBe(true);
        expect(api.importTeamsFile).not.toHaveBeenCalled();
    });

    it('is a modal dialog with an accessible name and closes on Escape', async () => {
        const onClose = vi.fn();
        await act(async () => {
            root.render(<ImportTeamsFromFilePanel contestId={5} onImported={onImported} onClose={onClose} />);
        });
        const dialog = container.querySelector('dialog') as HTMLDialogElement;
        expect(dialog.getAttribute('role')).toBe('dialog');
        expect(dialog.getAttribute('aria-modal')).toBe('true');
        const name = document.getElementById(dialog.getAttribute('aria-labelledby')!);
        expect(name?.textContent).toContain('Import teams from a file');
        await act(async () => {
            dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
        });
        expect(onClose).toHaveBeenCalledTimes(1);
    });
});
