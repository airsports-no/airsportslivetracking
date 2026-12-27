/** A replay's span: from the start to the end time, both included. */
export interface ReplaySpan {
    start: Date;
    end: Date;
}

/** Margin around one contestant's flight, so the replay starts just before their first position and ends just after. */
const FLIGHT_MARGIN_MS = 60_000;

/**
 * The span of one contestant's flight, from their first position to their last with a minute either side, or null when
 * they have no positions. Positions arrive sorted, but the first and last are looked up rather than assumed.
 */
export function flightSpan(positions: { time: string }[] | undefined): ReplaySpan | null {
    if (!positions || positions.length === 0) return null;
    let first = Infinity;
    let last = -Infinity;
    for (const p of positions) {
        const t = new Date(p.time).getTime();
        if (t < first) first = t;
        if (t > last) last = t;
    }
    return { start: new Date(first - FLIGHT_MARGIN_MS), end: new Date(last + FLIGHT_MARGIN_MS) };
}

/** The time moved into the span (unchanged when inside it). */
export function clampToSpan(time: Date, span: ReplaySpan): Date {
    if (time < span.start) return span.start;
    if (time > span.end) return span.end;
    return time;
}

// The first and last time of each positions array. The arrays are replaced, never changed, when positions arrive, so
// the whole span, computed again on every arrival, only looks through the contestants whose positions changed.
const extentCache = new WeakMap<object, [number, number]>();

function extentOf(positions: { time: string }[]): [number, number] {
    let extent = extentCache.get(positions);
    if (!extent) {
        let first = Infinity;
        let last = -Infinity;
        for (const p of positions) {
            const t = new Date(p.time).getTime();
            if (t < first) first = t;
            if (t > last) last = t;
        }
        extent = [first, last];
        extentCache.set(positions, extent);
    }
    return extent;
}

/**
 * The span of every contestant's positions, from the first to the last (no margin), or null when there are none. It is
 * computed again whenever the positions change, so a selection cleared later goes back to the whole replay as it is now.
 */
export function wholeSpan(positionsByContestant: Record<number, { time: string }[]>): ReplaySpan | null {
    let first = Infinity;
    let last = -Infinity;
    for (const positions of Object.values(positionsByContestant)) {
        const [start, end] = extentOf(positions);
        if (start < first) first = start;
        if (end > last) last = end;
    }
    return first === Infinity ? null : { start: new Date(first), end: new Date(last) };
}

/** The span covering both [a] and [b], or the one there is. */
export function unionSpan(a: ReplaySpan | null, b: ReplaySpan | null): ReplaySpan | null {
    if (!a || !b) return a ?? b;
    return { start: a.start < b.start ? a.start : b.start, end: a.end > b.end ? a.end : b.end };
}

/**
 * Where the replay clock goes when the selected pilot(s) change, so that it follows the new replay span. A replay that
 * had reached the end of the previous span (the finished flight, its whole log) is at the end of the new one: the next
 * pilot's flight is shown finished too, not cut at the previous pilot's landing. Any other time stays where it is (a
 * time outside the new span is then moved into it, see clampToSpan); null means the clock does not move.
 */
export function clockAfterSelectionChange(time: Date, previous: ReplaySpan | null, next: ReplaySpan | null): Date | null {
    if (!previous || !next) return null;
    if (time.getTime() < previous.end.getTime()) return null;
    return time.getTime() === next.end.getTime() ? null : next.end;
}
