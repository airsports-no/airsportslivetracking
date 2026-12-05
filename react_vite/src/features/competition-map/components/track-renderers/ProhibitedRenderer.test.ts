// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { INFO_ZONE_COLOR, zonePathStyle } from './ProhibitedRenderer';

describe('zonePathStyle', () => {
    it('draws an info zone with the route editor blue, a 2 px dashed outline and a visible fill', () => {
        const style = zonePathStyle('info');
        expect(style.color).toBe('#3b82f6');
        expect(style.fillColor).toBe(INFO_ZONE_COLOR);
        expect(style.weight).toBe(2);
        expect(style.dashArray).toBeTruthy();
        expect(style.fillOpacity).toBeGreaterThanOrEqual(0.2);
    });

    it('leaves the zones that cost points as they were', () => {
        expect(zonePathStyle('prohibited')).toEqual({ color: 'red', weight: 1 });
        expect(zonePathStyle('penalty')).toEqual({ color: 'orange', weight: 1 });
    });
});
