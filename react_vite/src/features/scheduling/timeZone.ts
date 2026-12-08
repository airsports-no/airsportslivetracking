// Times of the scheduling page in the contest's time zone, whatever the zone of the browser. Only `Intl` is used (no
// time-zone library): the offset of a zone at an instant is found by formatting the instant in the zone.

const MINUTE_MS = 60000;

const partsFormatters = new Map<string, Intl.DateTimeFormat>();

const partsFormatter = (zone: string): Intl.DateTimeFormat => {
    let formatter = partsFormatters.get(zone);
    if (!formatter) {
        formatter = new Intl.DateTimeFormat('en-US', {
            timeZone: zone,
            hourCycle: 'h23',
            year: 'numeric',
            month: '2-digit',
            day: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit',
        });
        partsFormatters.set(zone, formatter);
    }
    return formatter;
};

/** A zone name the browser knows; anything else (an empty or misspelled name) is read as UTC. */
export const knownZone = (zone: string | null | undefined): string => {
    if (!zone) return 'UTC';
    try {
        partsFormatter(zone);
        return zone;
    } catch {
        return 'UTC';
    }
};

/** The zone's offset from UTC at the instant, in milliseconds (positive east of Greenwich). */
export const zoneOffsetMs = (utcMillis: number, zone: string): number => {
    const parts = partsFormatter(knownZone(zone)).formatToParts(new Date(utcMillis));
    const part = (type: string) => Number(parts.find((p) => p.type === type)?.value);
    const asIfUtc = Date.UTC(part('year'), part('month') - 1, part('day'), part('hour'), part('minute'), part('second'));
    // The formatted time has no milliseconds: compare with the instant cut to whole seconds.
    return asIfUtc - Math.floor(utcMillis / 1000) * 1000;
};

/** "YYYY-MM-DDTHH:mm" as read on the wall in the zone (the value of a datetime-local input). */
export const formatInTimeZone = (date: Date | null, zone: string): string => {
    if (!date) return '';
    const parts = new Intl.DateTimeFormat('en-US', {
        timeZone: knownZone(zone),
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23',
    }).formatToParts(date);
    const part = (type: string) => parts.find((p) => p.type === type)?.value;
    return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`;
};

/**
 * The inverse of formatInTimeZone: `wallTime` ("YYYY-MM-DDTHH:mm") is a reading of the clock in `zone`, not in the browser's
 * own zone (`new Date(wallTime)` would shift it by the difference). The offset is found by round-tripping a guess through
 * Intl, with a second pass for a wall time right around a change of offset.
 */
export const zonedWallTimeToDate = (wallTime: string, zone: string): Date => {
    const [datePart, timePart] = wallTime.split('T');
    const [year, month, day] = datePart.split('-').map(Number);
    const [hour, minute] = timePart.split(':').map(Number);
    const utcGuess = Date.UTC(year, month - 1, day, hour, minute);
    const offset = zoneOffsetMs(utcGuess, zone);
    let corrected = utcGuess - offset;
    const offset2 = zoneOffsetMs(corrected, zone);
    if (offset2 !== offset) corrected = utcGuess - offset2;
    return new Date(corrected);
};

export type TimeKind = 'time' | 'datetime' | 'date' | 'iso';

const pad = (n: number) => String(n).padStart(2, '0');

/**
 * An instant as read in the zone: 'time' is 09:05, 'date' is 2026-12-20, 'datetime' is 2026-12-20 09:05, 'iso' is the
 * instant with the zone's offset (2026-12-20T09:05:00+01:00).
 */
export const formatInZone = (value: string | number | Date | null | undefined, zone: string, kind: TimeKind = 'time'): string => {
    if (value === null || value === undefined || value === '') return '';
    const ms = new Date(value).getTime();
    if (Number.isNaN(ms)) return '';
    const zoned = new Date(ms + zoneOffsetMs(ms, zone));
    const date = `${zoned.getUTCFullYear()}-${pad(zoned.getUTCMonth() + 1)}-${pad(zoned.getUTCDate())}`;
    const time = `${pad(zoned.getUTCHours())}:${pad(zoned.getUTCMinutes())}`;
    if (kind === 'time') return time;
    if (kind === 'date') return date;
    if (kind === 'datetime') return `${date} ${time}`;
    const offsetMinutes = Math.round(zoneOffsetMs(ms, zone) / MINUTE_MS);
    const sign = offsetMinutes < 0 ? '-' : '+';
    const abs = Math.abs(offsetMinutes);
    return `${date}T${time}:${pad(zoned.getUTCSeconds())}${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
};

/** The short name of the zone at the instant, "CEST", or "GMT+2" where the browser has no abbreviation. */
export const zoneAbbreviation = (value: string | number | Date, zone: string): string => {
    const parts = new Intl.DateTimeFormat('en-GB', { timeZone: knownZone(zone), timeZoneName: 'short' }).formatToParts(new Date(value));
    return parts.find((p) => p.type === 'timeZoneName')?.value ?? zone;
};

/** "Europe/Oslo (CEST, UTC+02:00)": the zone as the organiser should read it on the axis and on paper. */
export const zoneLabel = (value: string | number | Date, zone: string): string => {
    const offsetMinutes = Math.round(zoneOffsetMs(new Date(value).getTime(), zone) / MINUTE_MS);
    const sign = offsetMinutes < 0 ? '-' : '+';
    const abs = Math.abs(offsetMinutes);
    return `${zone} (${zoneAbbreviation(value, zone)}, UTC${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)})`;
};

/** An instant cut to a whole minute (a drag snaps to it). */
export const roundToMinute = (ms: number): number => Math.round(ms / MINUTE_MS) * MINUTE_MS;

// ---- vis-timeline -----------------------------------------------------------------------------------------------------
//
// vis-timeline builds its axis from moment objects that its `moment` option creates. A moment can carry a fixed UTC offset,
// but a zone's offset changes at a DST switch, and the axis steps over one. moment calls `moment.updateOffset(mom, keepTime)`
// after it creates or changes a moment; a moment tagged with a zone gets the zone's offset for its instant there (this is
// how moment-timezone works, with the zone data of Intl instead of a data file). Only moments of the zone are tagged.

type MomentLike = any;

const offsetCache = new Map<string, number>();

const cachedOffsetMinutes = (utcMillis: number, zone: string): number => {
    const key = `${zone}|${Math.floor(utcMillis / MINUTE_MS)}`;
    let offset = offsetCache.get(key);
    if (offset === undefined) {
        if (offsetCache.size > 20000) offsetCache.clear();
        offset = Math.round(zoneOffsetMs(utcMillis, zone) / MINUTE_MS);
        offsetCache.set(key, offset);
    }
    return offset;
};

const installed = new WeakSet<object>();

/** Teaches a moment library to follow a zone's offset for moments that carry `_z` (see above). Safe to call again. */
export const installZoneSupport = (momentLib: MomentLike): void => {
    if (installed.has(momentLib)) return;
    installed.add(momentLib);
    if (Array.isArray(momentLib.momentProperties) && !momentLib.momentProperties.includes('_z')) {
        momentLib.momentProperties.push('_z');
    }
    const previous = momentLib.updateOffset;
    momentLib.updateOffset = function (mom: MomentLike, keepTime?: boolean) {
        const zone = mom && mom._z;
        if (!zone) {
            if (typeof previous === 'function') previous.call(this, mom, keepTime);
            return;
        }
        const offsetMinutes = cachedOffsetMinutes(mom.valueOf(), zone);
        mom.utcOffset(offsetMinutes, keepTime);
        mom._z = zone;
    };
};

/** The `moment` option of vis-timeline for the zone: every date the axis and the labels use is read in the zone. */
export const zoneMoment = (momentLib: MomentLike, zone: string) => {
    installZoneSupport(momentLib);
    const name = knownZone(zone);
    return (...args: unknown[]) => {
        const mom = momentLib(...args);
        mom._z = name;
        momentLib.updateOffset(mom, false);
        return mom;
    };
};
