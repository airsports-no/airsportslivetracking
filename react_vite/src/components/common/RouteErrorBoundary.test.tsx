// @vitest-environment jsdom
import React, { act, lazy, Suspense } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import * as Sentry from '@sentry/react';
import type { ErrorEvent } from '@sentry/react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import RouteErrorBoundary from './RouteErrorBoundary';
import {
    STALE_RELOAD_GUARD_KEY,
    STALE_RELOAD_GUARD_MS,
    dropEventDuringStaleBuildReload,
    installStaleBuildReload,
    resetStaleBuildReloadInProgress,
} from '../../utils/staleBuildReload';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

// Events that got past FrontendApp.tsx's beforeSend; none is really sent.
const reported: ErrorEvent[] = [];

// What React.lazy sees after preventDefault() on `vite:preloadError`: Vite resolves the import as undefined.
// A new one per test: React.lazy caches its result.
function lazyFromStaleChunk() {
    const Lazy = lazy(() => Promise.resolve(undefined as unknown as { default: React.FC }));
    return <Lazy />;
}

function Broken(): React.ReactElement {
    throw new Error('A real bug');
}

describe('RouteErrorBoundary', () => {
    let container: HTMLDivElement;
    let root: Root;
    const reload = vi.fn();

    beforeAll(() => {
        Sentry.init({
            dsn: 'https://public@sentry.example.invalid/1',
            defaultIntegrations: false,
            beforeSend: (event) => {
                const kept = dropEventDuringStaleBuildReload(event);
                if (kept) reported.push(kept);
                return null;
            },
        });
        installStaleBuildReload();
    });

    afterAll(async () => {
        await Sentry.close();
    });

    beforeEach(() => {
        reported.length = 0;
        reload.mockClear();
        sessionStorage.clear();
        resetStaleBuildReloadInProgress();
        Object.defineProperty(window, 'location', { configurable: true, value: { reload } });
        vi.spyOn(console, 'error').mockImplementation(() => {});
        container = document.createElement('div');
        document.body.appendChild(container);
        root = createRoot(container);
    });

    afterEach(() => {
        act(() => root.unmount());
        container.remove();
        vi.restoreAllMocks();
    });

    async function render(element: React.ReactElement) {
        await act(async () => {
            root.render(
                <MemoryRouter>
                    <RouteErrorBoundary>
                        <Suspense fallback={<p>Loading</p>}>{element}</Suspense>
                    </RouteErrorBoundary>
                </MemoryRouter>,
            );
        });
        await Sentry.flush(1000);
    }

    function preloadError(): Event {
        const event = new Event('vite:preloadError', { cancelable: true });
        window.dispatchEvent(event);
        return event;
    }

    it('after a stale-build reload started, shows the neutral state and reports nothing', async () => {
        expect(preloadError().defaultPrevented).toBe(true);
        expect(reload).toHaveBeenCalledTimes(1);

        await render(lazyFromStaleChunk());

        expect(container.textContent).toContain('Updating to the latest version...');
        expect(container.textContent).not.toContain('Something went wrong');
        expect(reported).toEqual([]);
        // The boundary does not ask for a second reload (the guard would decline it and show the Reload button)
        expect(reload).toHaveBeenCalledTimes(1);
    });

    it('without a reload, the same lazy error is shown and reported as before', async () => {
        await render(lazyFromStaleChunk());

        expect(container.textContent).toContain('Something went wrong');
        expect(reported).toHaveLength(1);
        expect(reported[0].exception?.values?.[0]?.value).toMatch(/default/);
    });

    it('when the guard declined the reload, errors are shown and reported as before', async () => {
        sessionStorage.setItem(STALE_RELOAD_GUARD_KEY, String(Date.now() - STALE_RELOAD_GUARD_MS / 2));
        expect(preloadError().defaultPrevented).toBe(false);
        expect(reload).not.toHaveBeenCalled();

        await render(<Broken />);

        expect(container.textContent).toContain('Something went wrong');
        expect(reported).toHaveLength(1);
        expect(reported[0].exception?.values?.[0]?.value).toBe('A real bug');
    });
});
