import * as Sentry from '@sentry/react';

// A tab opened before a deploy still references chunk/CSS file names (hashed, see vite.config.js) that the new build
// replaced, so a lazy import() or its CSS preload fails with "Unable to preload CSS for ..." or "Failed to fetch
// dynamically imported module". Only a fresh page load picks up the new build. Vite reports the failure as the
// `vite:preloadError` window event (https://vite.dev/guide/build#load-error-handling); calling preventDefault() on it
// stops the error from being thrown. This module reloads once in response.

export const STALE_RELOAD_GUARD_KEY = 'aslt-chunk-reload-attempted';
// A reload is not repeated within this long: a reload that did not help (asset really gone, offline, server failing)
// would otherwise loop. Later it is allowed again, as a later deploy makes the tab's chunks stale in the same way.
export const STALE_RELOAD_GUARD_MS = 60_000;

/**
 * Reloads the page unless it already did so within STALE_RELOAD_GUARD_MS. Returns true when a reload was started.
 * The guard is the time of the last reload in sessionStorage. When sessionStorage is unavailable (private mode,
 * embedded web views of the mobile apps, JAVASCRIPT-REACT-Y) there is no way to tell "one reload fixes it" from
 * "this will loop", so it does not reload at all.
 *
 * Unsaved work: location.reload() fires `beforeunload`, so editors that guard against leaving (the route editor and
 * scorecard editor register such handlers while dirty) make the browser ask first. That prompt is the project's only
 * mechanism; there is no other way for this module to know about unsaved state.
 */
export function reloadOnceForStaleBuild(): boolean {
    try {
        const last = Number(sessionStorage.getItem(STALE_RELOAD_GUARD_KEY));
        if (last && Date.now() - last < STALE_RELOAD_GUARD_MS) {
            return false;
        }
        sessionStorage.setItem(STALE_RELOAD_GUARD_KEY, String(Date.now()));
    } catch {
        return false;
    }
    window.location.reload();
    return true;
}

let installed = false;

/** Listens for `vite:preloadError` and reloads once. Safe to call from every entry point: it installs one listener. */
export function installStaleBuildReload(): void {
    if (installed || typeof window === 'undefined') return;
    installed = true;
    window.addEventListener('vite:preloadError', (event) => {
        if (reloadOnceForStaleBuild()) {
            // Expected after a deploy: leave a breadcrumb only, not an error event.
            Sentry.addBreadcrumb({
                category: 'deploy',
                level: 'info',
                message: 'Reloading after a failed chunk preload (stale build)',
                data: { error: String((event as Event & { payload?: unknown }).payload) },
            });
            event.preventDefault();
        }
        // Otherwise the error is thrown as before: the error boundary shows and Sentry gets it.
    });
}
