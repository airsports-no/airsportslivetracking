import { describe, expect, it } from 'vitest';
import type { LatLng, RoutePoint } from '../../types';
import { getDestinationPoint } from '../../utils/geoUtils';
import { curvePointAt } from './curveSplit';
import { routeLegs } from './routeIntegrity';
import { unknownLegBends } from './unknownLegBend';
import {
  CURVE_END_NOT_A_TURN_POINT_NOTICE,
  CURVE_STARTS_AT_UNKNOWN_LEG_NOTICE,
  NOT_A_CURVED_LEG_NOTICE,
  placeUnknownLegOnCurve,
} from './unknownLegCurve';
import { TOO_CLOSE_TO_LEG_END_NOTICE } from './curveSplit';

const point = (id: string, at: LatLng, overrides: Partial<RoutePoint> = {}): RoutePoint => ({
  id,
  name: id,
  type: 'tp',
  featureType: 'route_waypoint',
  lat: at.lat,
  lng: at.lng,
  width: 1852,
  isTiming: true,
  isPassing: true,
  segmentType: 'straight',
  ...overrides,
});

const START: LatLng = { lat: 60, lng: 11 };

// SP, then a curved leg to E (8 km east, bulging to the right), then N and FP
const curvedRoute = (): RoutePoint[] => {
  const e = getDestinationPoint(START, 8000, 90);
  const control = getDestinationPoint(getDestinationPoint(START, 4000, 90), 1500, 180);
  return [
    point('sp', START, { type: 'sp' }),
    point('e', e, { segmentType: 'curved', controlLat: control.lat, controlLng: control.lng }),
    point('n', getDestinationPoint(e, 5000, 160)),
    point('fp', getDestinationPoint(e, 9000, 120), { type: 'fp' }),
  ];
};

const curveOf = (points: RoutePoint[], toId: string) => {
  const index = points.findIndex((item) => item.id === toId);
  return { from: points[index - 1], to: points[index], control: { lat: points[index].controlLat as number, lng: points[index].controlLng as number } };
};

describe('placeUnknownLegOnCurve', () => {
  const route = curvedRoute();
  const onTheCurve = (t: number) => {
    const { from, to, control } = curveOf(route, 'e');
    return curvePointAt(from, control, to, t);
  };

  it('puts the unknown-leg point on the curve at the click and makes the waypoint the curve ended at its first extension', () => {
    const result = placeUnknownLegOnCurve(route, [], onTheCurve(0.6));
    if (result.kind !== 'placed') throw new Error('expected the point to be placed');
    expect(result.routePoints.map((item) => item.type)).toEqual(['sp', 'ul', 'tp', 'fp']);
    expect(result.routePoints.map((item) => item.id)).not.toContain('e');
    const trigger = result.routePoints[1];
    expect(trigger.id).toBe(result.triggerId);
    expect(trigger.featureType).toBe('route_waypoint');
    expect(trigger.segmentType).toBe('curved');
    // The click was on the curve, so the point is where it was clicked (to a metre or so)
    const clicked = onTheCurve(0.6);
    expect(Math.abs(trigger.lat - clicked.lat)).toBeLessThan(2e-5);
    expect(Math.abs(trigger.lng - clicked.lng)).toBeLessThan(2e-5);

    const [extension] = result.standalonePoints;
    expect(result.standalonePoints).toHaveLength(1);
    expect(extension).toMatchObject({ type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId: trigger.id, branchSequence: 0, segmentType: 'curved' });
    expect(extension.lat).toBe(route[1].lat);
    expect(extension.lng).toBe(route[1].lng);
  });

  it('keeps the shape of the curve: the two parts are the old curve, point for point', () => {
    const t = 0.6;
    const result = placeUnknownLegOnCurve(route, [], onTheCurve(t));
    if (result.kind !== 'placed') throw new Error('expected the point to be placed');
    const trigger = result.routePoints[1];
    const [extension] = result.standalonePoints;
    const { from, to, control } = curveOf(route, 'e');
    const first = { lat: trigger.controlLat as number, lng: trigger.controlLng as number };
    const second = { lat: extension.controlLat as number, lng: extension.controlLng as number };
    // The splitting parameter is the one of the click, found by the search: use the one that puts the point there
    for (const u of [0.1, 0.35, 0.5, 0.9]) {
      const a = curvePointAt(from, first, trigger, u);
      const b = curvePointAt(trigger, second, extension, u);
      // The first part covers the old curve up to the point, the second the rest: the old curve at the same distances
      const tSplit = (() => {
        let best = 0;
        let bestDistance = Infinity;
        for (let step = 0; step <= 10000; step += 1) {
          const candidate = curvePointAt(from, control, to, step / 10000);
          const distance = Math.hypot(candidate.lat - trigger.lat, candidate.lng - trigger.lng);
          if (distance < bestDistance) { bestDistance = distance; best = step / 10000; }
        }
        return best;
      })();
      const oldA = curvePointAt(from, control, to, tSplit * u);
      const oldB = curvePointAt(from, control, to, tSplit + (1 - tSplit) * u);
      expect(Math.abs(a.lat - oldA.lat)).toBeLessThan(1e-7);
      expect(Math.abs(a.lng - oldA.lng)).toBeLessThan(1e-7);
      expect(Math.abs(b.lat - oldB.lat)).toBeLessThan(1e-7);
      expect(Math.abs(b.lng - oldB.lng)).toBeLessThan(1e-7);
    }
  });

  it('makes a line without a bend at the point', () => {
    for (const t of [0.25, 0.5, 0.8]) {
      const result = placeUnknownLegOnCurve(route, [], onTheCurve(t));
      if (result.kind !== 'placed') throw new Error('expected the point to be placed');
      expect(unknownLegBends(result.routePoints, result.standalonePoints)).toEqual([]);
    }
  });

  it('leaves the true route going on from the point to the waypoint after the one the curve ended at, as a straight leg', () => {
    const withCurvedNext = route.map((item) => (item.id === 'n' ? { ...item, segmentType: 'curved' as const, controlLat: 60.01, controlLng: 11.2 } : item));
    const result = placeUnknownLegOnCurve(withCurvedNext, [], onTheCurve(0.5));
    if (result.kind !== 'placed') throw new Error('expected the point to be placed');
    const next = result.routePoints[2];
    expect(next.id).toBe('n');
    expect(next.segmentType).toBe('straight');
    expect(next.controlLat).toBeUndefined();
    expect(result.routePoints[3].id).toBe('fp');
  });

  it('does not change the points it was given, and adds the extension to the standalone points already there', () => {
    const before = JSON.stringify(route);
    const others = [point('cat', { lat: 61, lng: 12 }, { type: 'catalogue_turnpoint', featureType: 'catalogue_turnpoint' })];
    const result = placeUnknownLegOnCurve(route, others, onTheCurve(0.5));
    expect(JSON.stringify(route)).toBe(before);
    if (result.kind !== 'placed') throw new Error('expected the point to be placed');
    expect(result.standalonePoints.map((item) => item.id)).toContain('cat');
    expect(result.standalonePoints).toHaveLength(2);
  });

  it('leaves the rest of the leg structure alone: a leg of the new route is a leg of the old curve', () => {
    const result = placeUnknownLegOnCurve(route, [], onTheCurve(0.5));
    if (result.kind !== 'placed') throw new Error('expected the point to be placed');
    const legs = routeLegs(result.routePoints);
    expect(legs.map((leg) => [leg.from.id, leg.to.type, leg.controls.length])).toEqual([
      ['sp', 'ul', 1],
      [result.triggerId, 'tp', 0],
      ['n', 'fp', 0],
    ]);
  });

  it('refuses a straight leg and says what to click', () => {
    const straight = route.map((item) => (item.id === 'e' ? { ...item, segmentType: 'straight' as const, controlLat: undefined, controlLng: undefined } : item));
    expect(placeUnknownLegOnCurve(straight, [], getDestinationPoint(START, 4000, 90))).toEqual({ kind: 'notice', message: NOT_A_CURVED_LEG_NOTICE });
  });

  it('refuses a curve that does not end at an ordinary turn point', () => {
    const toFinish = route.map((item) => (item.id === 'fp' ? { ...item, segmentType: 'curved' as const, controlLat: 60.05, controlLng: 11.3 } : item));
    const click = curvePointAt(toFinish[2], { lat: 60.05, lng: 11.3 }, toFinish[3], 0.5);
    expect(placeUnknownLegOnCurve(toFinish.map((item) => (item.id === 'e' ? { ...item, segmentType: 'straight' as const } : item)), [], click))
      .toEqual({ kind: 'notice', message: CURVE_END_NOT_A_TURN_POINT_NOTICE });
  });

  it('refuses the leg that leaves an unknown-leg point', () => {
    const afterUnknownLeg = route.map((item) => (item.id === 'sp' ? { ...item, type: 'ul' as const } : item));
    expect(placeUnknownLegOnCurve(afterUnknownLeg, [], onTheCurve(0.5))).toEqual({ kind: 'notice', message: CURVE_STARTS_AT_UNKNOWN_LEG_NOTICE });
  });

  it('refuses a click at the very end of the curve', () => {
    expect(placeUnknownLegOnCurve(route, [], onTheCurve(0.995))).toEqual({ kind: 'notice', message: TOO_CLOSE_TO_LEG_END_NOTICE });
    expect(placeUnknownLegOnCurve(route, [], onTheCurve(0.004))).toEqual({ kind: 'notice', message: TOO_CLOSE_TO_LEG_END_NOTICE });
  });

  it('refuses a route without legs', () => {
    expect(placeUnknownLegOnCurve([point('sp', START, { type: 'sp' })], [], START)).toEqual({ kind: 'notice', message: NOT_A_CURVED_LEG_NOTICE });
  });
});
