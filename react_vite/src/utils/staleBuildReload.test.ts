// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    STALE_RELOAD_GUARD_KEY,
    STALE_RELOAD_GUARD_MS,
    STALE_RELOAD_PENDING_MS,
    dropEventDuringStaleBuildReload,
    installStaleBuildReload,
    isStaleBuildReloadInProgress,
    reloadOnceForStaleBuild,
    resetStaleBuildReloadInProgress,
    staleBuildReloadPendingMsLeft,
} from './staleBuildReload';

const reload = vi.fn();

function fire(): Event {
    const event = new Event('vite:preloadError', { cancelable: true });
    window.dispatchEvent(event);
    return event;
}

describe('staleBuildReload', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-01-01T12:00:00Z'));
        reload.mockClear();
        sessionStorage.clear();
        resetStaleBuildReloadInProgress();
        Object.defineProperty(window, 'location', { configurable: true, value: { reload } });
    });
    afterEach(() => {
        vi.useRealTimers();
        vi.restoreAllMocks();
    });

    it('reloads once on the first failure and prevents the default', () => {
        installStaleBuildReload();
        const event = fire();
        expect(reload).toHaveBeenCalledTimes(1);
        expect(event.defaultPrevented).toBe(true);
    });

    it('does not reload again, nor prevent the default, on a second failure within the window', () => {
        installStaleBuildReload();
        fire();
        vi.advanceTimersByTime(STALE_RELOAD_GUARD_MS - 1);
        const event = fire();
        expect(reload).toHaveBeenCalledTimes(1);
        expect(event.defaultPrevented).toBe(false);
    });

    it('may reload again after the window', () => {
        installStaleBuildReload();
        fire();
        vi.advanceTimersByTime(STALE_RELOAD_GUARD_MS + 1);
        const event = fire();
        expect(reload).toHaveBeenCalledTimes(2);
        expect(event.defaultPrevented).toBe(true);
    });

    it('does not reload without sessionStorage', () => {
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
            throw new Error('denied');
        });
        installStaleBuildReload();
        const event = fire();
        expect(reload).not.toHaveBeenCalled();
        expect(event.defaultPrevented).toBe(false);
    });

    it('does not reload when the guard cannot be written', () => {
        vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
            throw new Error('quota');
        });
        expect(reloadOnceForStaleBuild()).toBe(false);
        expect(reload).not.toHaveBeenCalled();
    });

    it('records the time of the reload in the guard', () => {
        reloadOnceForStaleBuild();
        expect(sessionStorage.getItem(STALE_RELOAD_GUARD_KEY)).toBe(String(Date.now()));
    });

    it('installs the listener once however often it is called', () => {
        // The listener is already on window from the earlier tests; with one listener, one event is one reload
        // (two listeners would find the guard set by the first and still reload only once, so count the writes).
        const set = vi.spyOn(Storage.prototype, 'setItem');
        installStaleBuildReload();
        installStaleBuildReload();
        fire();
        expect(set).toHaveBeenCalledTimes(1);
        expect(reload).toHaveBeenCalledTimes(1);
    });

    describe('reload in progress', () => {
        const event = { message: "Cannot read properties of undefined (reading 'default')" };

        it('is not in progress, and lets Sentry events through, before any reload', () => {
            expect(isStaleBuildReloadInProgress()).toBe(false);
            expect(dropEventDuringStaleBuildReload(event)).toBe(event);
        });

        it('is in progress once a reload has started, and drops Sentry events then', () => {
            installStaleBuildReload();
            fire();
            expect(isStaleBuildReloadInProgress()).toBe(true);
            expect(dropEventDuringStaleBuildReload(event)).toBeNull();
        });

        it('ends after STALE_RELOAD_PENDING_MS, as a page still running then did not reload (prompt cancelled)', () => {
            reloadOnceForStaleBuild();
            vi.advanceTimersByTime(STALE_RELOAD_PENDING_MS - 1);
            expect(isStaleBuildReloadInProgress()).toBe(true);
            vi.advanceTimersByTime(1);
            expect(isStaleBuildReloadInProgress()).toBe(false);
            expect(dropEventDuringStaleBuildReload(event)).toBe(event);
        });

        it('tells how long the window has left', () => {
            expect(staleBuildReloadPendingMsLeft()).toBe(0);
            reloadOnceForStaleBuild();
            expect(staleBuildReloadPendingMsLeft()).toBe(STALE_RELOAD_PENDING_MS);
            vi.advanceTimersByTime(4_000);
            expect(staleBuildReloadPendingMsLeft()).toBe(STALE_RELOAD_PENDING_MS - 4_000);
            vi.advanceTimersByTime(STALE_RELOAD_PENDING_MS);
            expect(staleBuildReloadPendingMsLeft()).toBe(0);
        });

        it('is not in progress when the guard declined the reload', () => {
            sessionStorage.setItem(STALE_RELOAD_GUARD_KEY, String(Date.now()));
            expect(reloadOnceForStaleBuild()).toBe(false);
            expect(isStaleBuildReloadInProgress()).toBe(false);
            expect(dropEventDuringStaleBuildReload(event)).toBe(event);
        });

        it('is not in progress without sessionStorage', () => {
            vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
                throw new Error('denied');
            });
            installStaleBuildReload();
            fire();
            expect(isStaleBuildReloadInProgress()).toBe(false);
        });
    });
});
