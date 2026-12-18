import React, { useEffect, useState } from 'react';
import * as Sentry from '@sentry/react';
import { Link } from 'react-router-dom';
import routes from '../../routes.json';
import {
    isStaleBuildReloadInProgress,
    reloadOnceForStaleBuild,
    staleBuildReloadPendingMsLeft,
} from '../../utils/staleBuildReload';

interface RouteErrorBoundaryProps {
    children: React.ReactNode;
}

// Browsers phrase a failed dynamic import() differently (Chrome: "Failed to fetch dynamically
// imported module", Firefox: "error loading dynamically imported module", Safari: "Importing a
// module script failed") - match all three rather than one browser's wording. Vite's own
// "Unable to preload CSS for <url>" is the same stale-deploy failure for a chunk's stylesheet
// (Sentry JAVASCRIPT-REACT-K, JAVASCRIPT-REACT-16).
const CHUNK_LOAD_ERROR_PATTERN = /failed to fetch dynamically imported module|error loading dynamically imported module|importing a module script failed|unable to preload css/i;

function isChunkLoadError(error: unknown): boolean {
    const message = error instanceof Error ? error.message : String(error);
    return CHUNK_LOAD_ERROR_PATTERN.test(message);
}

/**
 * Shown while a stale-build reload is pending (see STALE_RELOAD_PENDING_MS in utils/staleBuildReload.ts), and
 * re-rendered as `fallback` when the window ends: a reload cancelled at a beforeunload prompt leaves the page
 * running, and the page must not keep saying "Updating..." without a way out.
 */
function UpdatingUntilReloadOrTimeout({ fallback }: { fallback: React.ReactNode }) {
    const [pending, setPending] = useState(isStaleBuildReloadInProgress);
    useEffect(() => {
        if (!pending) return undefined;
        const timer = window.setTimeout(() => setPending(false), staleBuildReloadPendingMsLeft());
        return () => window.clearTimeout(timer);
    }, [pending]);
    if (!pending) return <>{fallback}</>;
    return (
        <div className="hero min-h-screen bg-base-200">
            <div className="hero-content text-center">
                <p className="py-6">Updating to the latest version...</p>
            </div>
        </div>
    );
}

function NewVersionFallback() {
    return (
        <div className="hero min-h-screen bg-base-200">
            <div className="hero-content text-center">
                <div className="max-w-md">
                    <p className="py-6">A new version is available. Reload the page to update.</p>
                    <button className="btn btn-primary" onClick={() => window.location.reload()}>
                        Reload
                    </button>
                </div>
            </div>
        </div>
    );
}

function ErrorFallback() {
    return (
        <div className="hero min-h-screen bg-base-200">
            <div className="hero-content text-center">
                <div className="max-w-md">
                    <h1 className="text-2xl font-bold">Something went wrong</h1>
                    <p className="py-6">This page ran into an error. Reloading usually fixes it.</p>
                    <div className="flex gap-2 justify-center">
                        <button className="btn btn-primary" onClick={() => window.location.reload()}>
                            Reload
                        </button>
                        <Link to={routes.HOME} className="btn btn-ghost">
                            Go home
                        </Link>
                    </div>
                </div>
            </div>
        </div>
    );
}

/**
 * Contains a rendering crash to the current page instead of letting it bubble up to the
 * single app-wide Sentry.ErrorBoundary in FrontendApp.tsx, which unmounts the entire SPA to
 * a blank "Something went wrong, reload the page" screen for every open tab/page, not just
 * the one that actually broke. FrontendRouter.tsx wraps each route in this with
 * `key={location.pathname}`, so navigating to a different page - even a different param on
 * the same route - remounts a fresh boundary instead of getting stuck showing this fallback.
 */
export default function RouteErrorBoundary({ children }: RouteErrorBoundaryProps) {
    return (
        <Sentry.ErrorBoundary
            onError={(error) => {
                // A dynamic import() 404ing means this tab references a chunk hash from a since-replaced deploy; only
                // a fresh page load fixes it. The `vite:preloadError` listener (utils/staleBuildReload.ts) handles
                // Vite's own preload failures; this covers the ones that still reach the boundary (e.g. Safari's
                // "Importing a module script failed"). Both share one reload guard: at most one reload per minute.
                // While a reload is already under way, whatever broke is collateral of it: do not ask for another.
                if (isChunkLoadError(error) && !isStaleBuildReloadInProgress()) {
                    reloadOnceForStaleBuild();
                }
            }}
            // While a stale-build reload is pending, the failed lazy import surfaces as "Cannot read properties of
            // undefined (reading 'default')" (see STALE_RELOAD_PENDING_MS) and Sentry's beforeSend (FrontendApp.tsx)
            // drops its report: show the neutral state, and the controls if the page outlives the window.
            fallback={({ error }) => (
                <UpdatingUntilReloadOrTimeout
                    fallback={isChunkLoadError(error) ? <NewVersionFallback /> : <ErrorFallback />}
                />
            )}
        >
            {children}
        </Sentry.ErrorBoundary>
    );
}
