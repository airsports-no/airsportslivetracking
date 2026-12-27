import { describe, expect, it } from 'vitest';
import type { RoutePoint } from '../../types';
import { circleEntryPlacement, circleEntryWarnings } from './circleEntryPlacement';

// The route of the 2.A7 tutorial: CM at (60.8, 11.22), SP 1500 m west, WP 1200 m north. 0.00737 degrees of longitude
// at 60.8 N is about 400 m.
const marker = (featureType: RoutePoint['featureType'], lat: number, lng: number): RoutePoint => ({
  id: String(featureType),
  name: String(featureType),
  type: 'circle_center',
  segmentType: 'straight',
  width: 1,
  isTiming: false,
  isPassing: true,
  featureType,
  lat,
  lng,
});

const markers = (entryLat: number, entryLng: number): RoutePoint[] => [
  marker('circle_start_marker', 60.8, 11.19238),
  marker('circle_center_marker', 60.8, 11.22),
  marker('circle_entry_marker', entryLat, entryLng),
  marker('circle_exit_marker', 60.81078, 11.22),
];

describe('circleEntryPlacement', () => {
  it('accepts X on the SP-CM line, 400 m past CM', () => {
    expect(circleEntryPlacement(markers(60.8, 11.22737))?.valid).toBe(true);
    expect(circleEntryWarnings(markers(60.8, 11.22737))).toEqual([]);
  });

  it('accepts X a little before CM, within 75 m', () => {
    expect(circleEntryPlacement(markers(60.8, 11.2190))?.valid).toBe(true); // about 55 m before CM
  });

  it('warns of X 400 m before CM, between SP and CM: pilots may not be able to fly the straight entry', () => {
    const placement = circleEntryPlacement(markers(60.8, 11.21263));
    expect(placement?.valid).toBe(false);
    expect(placement?.centreDistanceM).toBeGreaterThan(350);
    const [warning] = circleEntryWarnings(markers(60.8, 11.21263));
    expect(warning).toMatch(/may not be able to fly a straight entry through CM/);
    expect(warning).toMatch(/circle entry not flown over SP and CM/);
  });

  it('warns of X past CM but well beside the SP-CM line', () => {
    expect(circleEntryPlacement(markers(60.8036, 11.22737))?.valid).toBe(false); // 400 m north of the line
  });

  it('finds markers loaded with their feature type only, as route points (no circle point type)', () => {
    const loaded = markers(60.8, 11.21263).map((p) => ({ ...p, type: 'tp' as const }));
    expect(circleEntryWarnings(loaded)).toHaveLength(1);
  });

  it('says nothing until SP, CM and X are all placed', () => {
    expect(circleEntryWarnings(markers(60.8, 11.21263).filter((p) => p.featureType !== 'circle_start_marker'))).toEqual([]);
  });
});
