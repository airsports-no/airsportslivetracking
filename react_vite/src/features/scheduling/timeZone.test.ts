// A browser in Los Angeles looking at a contest in Oslo: every time of the page is the contest's. (The zone of the process
// is set before anything reads a date; the helpers must not depend on it.)
(globalThis as any).process.env.TZ = 'America/Los_Angeles';

import moment from 'moment';
import { describe, expect, it } from 'vitest';
import {
    formatInTimeZone,
    formatInZone,
    installZoneSupport,
    roundToMinute,
    zoneAbbreviation,
    zoneLabel,
    zoneMoment,
    zoneOffsetMs,
    zonedWallTimeToDate,
} from './timeZone';

const OSLO = 'Europe/Oslo';
// 2026-12-20 08:00 UTC is 09:00 in Oslo (winter) and 00:00 in Los Angeles
const WINTER = Date.UTC(2026, 11, 20, 8, 0);
const SUMMER = Date.UTC(2026, 5, 20, 7, 0); // 09:00 in Oslo

describe('the test runs in another zone than the contest', () => {
    it('is set up with a browser clock that differs from Oslo', () => {
        expect(new Date(WINTER).getHours()).toBe(0);
    });
});

describe('formatInZone', () => {
    it('reads an instant in the contest zone, not the browser zone', () => {
        expect(formatInZone(WINTER, OSLO, 'time')).toBe('09:00');
        expect(formatInZone(new Date(WINTER).toISOString(), OSLO, 'datetime')).toBe('2026-12-20 09:00');
        expect(formatInZone(WINTER, OSLO, 'date')).toBe('2026-12-20');
    });

    it('uses the offset of the day: winter and summer time', () => {
        expect(formatInZone(SUMMER, OSLO, 'time')).toBe('09:00');
        expect(formatInZone(SUMMER, OSLO, 'iso')).toBe('2026-06-20T09:00:00+02:00');
        expect(formatInZone(WINTER, OSLO, 'iso')).toBe('2026-12-20T09:00:00+01:00');
    });

    it('is right on both sides of the change to summer time (2026-03-29 01:00 UTC)', () => {
        const before = Date.UTC(2026, 2, 29, 0, 59);
        const after = Date.UTC(2026, 2, 29, 1, 0);
        expect(formatInZone(before, OSLO, 'time')).toBe('01:59');
        expect(formatInZone(after, OSLO, 'time')).toBe('03:00');
    });

    it('gives nothing for a missing or invalid time', () => {
        expect(formatInZone(null, OSLO)).toBe('');
        expect(formatInZone('not a date', OSLO)).toBe('');
    });

    it('names the zone', () => {
        expect(zoneAbbreviation(SUMMER, OSLO)).toMatch(/CEST|GMT\+2/);
        expect(zoneLabel(WINTER, OSLO)).toContain('Europe/Oslo');
        expect(zoneLabel(WINTER, OSLO)).toContain('UTC+01:00');
        expect(zoneLabel(SUMMER, OSLO)).toContain('UTC+02:00');
    });
});

describe('wall times of the form', () => {
    it('a wall time typed for the contest is that instant, whatever the browser zone', () => {
        const date = zonedWallTimeToDate('2026-12-20T09:00', OSLO);
        expect(date.toISOString()).toBe('2026-12-20T08:00:00.000Z');
        expect(formatInTimeZone(date, OSLO)).toBe('2026-12-20T09:00');
    });

    it('survives the day the clocks change', () => {
        expect(zonedWallTimeToDate('2026-03-29T04:00', OSLO).toISOString()).toBe('2026-03-29T02:00:00.000Z');
        expect(zonedWallTimeToDate('2026-10-25T04:00', OSLO).toISOString()).toBe('2026-10-25T03:00:00.000Z');
    });
});

describe('the axis of the timeline (moment with a zone)', () => {
    const make = (zone: string) => {
        installZoneSupport(moment);
        return zoneMoment(moment, zone);
    };

    it('formats an instant in the zone', () => {
        const m = make(OSLO)(WINTER);
        expect(m.format('HH:mm')).toBe('09:00');
        expect(m.valueOf()).toBe(WINTER);
    });

    it('keeps the instant when the day starts or the hour is set (the axis rounds down to a step)', () => {
        const m = make(OSLO)(WINTER).minutes(0).seconds(0);
        expect(m.valueOf()).toBe(WINTER);
        expect(make(OSLO)(WINTER + 37 * 60000).startOf('hour').valueOf()).toBe(WINTER);
        expect(make(OSLO)(WINTER + 3 * 3600000).startOf('day').format('YYYY-MM-DD HH:mm')).toBe('2026-12-20 00:00');
    });

    it('steps hour by hour across the change to summer time and shows the right hours', () => {
        const create = make(OSLO);
        // The clocks go from 02:00 to 03:00 at 01:00 UTC
        let current = create(Date.UTC(2026, 2, 28, 23, 0)); // 00:00 in Oslo
        const labels: string[] = [];
        for (let i = 0; i < 5; i++) {
            labels.push(current.format('HH:mm'));
            current = current.add(1, 'hour');
        }
        // 02:00 does not exist that night: the clock goes from 01:59 to 03:00
        expect(labels).toEqual(['00:00', '01:00', '03:00', '04:00', '05:00']);
        // The instants are an hour apart for real
        const a = create(Date.UTC(2026, 2, 29, 0, 0));
        expect(a.clone().add(1, 'hour').valueOf() - a.valueOf()).toBe(3600000);
        expect(a.format('HH:mm')).toBe('01:00');
        expect(a.clone().add(1, 'hour').format('HH:mm')).toBe('03:00');
    });

    it('steps by day across the change and keeps midnight', () => {
        const create = make(OSLO);
        const midnight = create(Date.UTC(2026, 2, 28, 23, 0)); // 2026-03-29 00:00 in Oslo
        const next = midnight.clone().add(1, 'day');
        expect(next.format('YYYY-MM-DD HH:mm')).toBe('2026-03-30 00:00');
        expect(next.valueOf() - midnight.valueOf()).toBe(23 * 3600000);
    });

    it('leaves other moments alone', () => {
        make(OSLO);
        const plain = moment.utc(WINTER);
        expect(plain.format('HH:mm')).toBe('08:00');
    });

    it('reads the offset of the zone at the instant', () => {
        expect(zoneOffsetMs(WINTER, OSLO)).toBe(3600000);
        expect(zoneOffsetMs(SUMMER, OSLO)).toBe(7200000);
        expect(zoneOffsetMs(WINTER, 'America/Los_Angeles')).toBe(-8 * 3600000);
    });
});

describe('roundToMinute', () => {
    it('snaps to a whole minute', () => {
        expect(roundToMinute(Date.UTC(2026, 11, 20, 8, 0, 29))).toBe(Date.UTC(2026, 11, 20, 8, 0));
        expect(roundToMinute(Date.UTC(2026, 11, 20, 8, 0, 31))).toBe(Date.UTC(2026, 11, 20, 8, 1));
    });
});
