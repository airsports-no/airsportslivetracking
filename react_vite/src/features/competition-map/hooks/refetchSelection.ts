// Which contestants a "stale connection" refetch must re-download. Pure so it can be unit tested.
//
// A contestant the client believes finished can still be missing positions: the finish message
// may have arrived while the position messages were lost (dropped websocket, sleeping tab), and
// a calculator running behind real time stores positions after the fact. Finished slices are
// CDN-cached, so refetching recently finished contestants is cheap.

import type { Contestant } from '../types';

/** Contestants whose flight ended within this period are refetched even if marked finished. */
export const RECENTLY_FINISHED_WINDOW_MS = 6 * 3600 * 1000;

function latestActivityMs(c: Contestant): number {
    const times = [c.finished_by_time, c.last_position_time]
        .map(t => (t ? new Date(t).getTime() : NaN))
        .filter(t => !Number.isNaN(t));
    return times.length ? Math.max(...times) : NaN;
}

export function contestantsToRefetch(
    contestants: Array<Contestant | undefined | null>,
    now: Date,
    recentWindowMs: number = RECENTLY_FINISHED_WINDOW_MS,
): Contestant[] {
    return contestants.filter((c): c is Contestant => {
        if (!c) return false;
        if (!c.contestanttrack?.calculator_finished) return true;
        const latest = latestActivityMs(c);
        return !Number.isNaN(latest) && now.getTime() - latest <= recentWindowMs;
    });
}
