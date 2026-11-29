// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    STALE_RELOAD_GUARD_KEY,
    STALE_RELOAD_GUARD_MS,
    installStaleBuildReload,
    reloadOnceForStaleBuild,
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
});
