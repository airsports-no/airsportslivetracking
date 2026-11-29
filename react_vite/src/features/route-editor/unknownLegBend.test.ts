import { describe, expect, it } from 'vitest';
import type { LatLng, RoutePoint } from '../../types';
import { getAngleDiff, getBearing, getDestinationPoint } from '../../utils/geoUtils';
import {
  inboundBearing,
  outboundBearing,
  UNKNOWN_LEG_BEND_TOLERANCE_DEGREES,
  unknownLegBendMessage,
  unknownLegBends,
  unknownLegBendWarnings,
} from './unknownLegBend';
import { curvePointAt, splitCurve } from './curveSplit';
import shared from './unknownLegBend.json';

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

const extension = (id: string, triggerId: string, at: LatLng, sequence: number, overrides: Partial<RoutePoint> = {}): RoutePoint => (
  point(id, at, { type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId: triggerId, branchSequence: sequence, isTiming: false, ...overrides })
);

const START: LatLng = { lat: 60, lng: 11 };
const EAST = 90;

// SP, an unknown-leg point 6 km east of it (the leg flies east), then TP2 and FP
const straightRoute = (): RoutePoint[] => {
  const ul = getDestinationPoint(START, 6000, EAST);
  return [
    point('sp', START, { type: 'sp' }),
    point('ul', ul, { type: 'ul' }),
    point('tp2', getDestinationPoint(ul, 5000, 160)),
    point('fp', getDestinationPoint(ul, 9000, 120), { type: 'fp' }),
  ];
};

const extensionAt = (route: RoutePoint[], bearing: number, metres = 3000, overrides: Partial<RoutePoint> = {}) => (
  extension('e1', 'ul', getDestinationPoint(route[1], metres, bearing), 0, overrides)
);

describe('the tolerance', () => {
  it('is the value shared with the backend', () => {
    expect(UNKNOWN_LEG_BEND_TOLERANCE_DEGREES).toBe(shared.toleranceDegrees);
    expect(UNKNOWN_LEG_BEND_TOLERANCE_DEGREES).toBeGreaterThanOrEqual(1);
    expect(UNKNOWN_LEG_BEND_TOLERANCE_DEGREES).toBeLessThanOrEqual(3);
  });
});

describe('unknownLegBends with a straight leg into the point', () => {
  const route = straightRoute();
  const bendsFor = (bearing: number, metres = 3000) => unknownLegBends(route, [extensionAt(route, bearing, metres)]);

  it('finds no bend when the extension continues the leg', () => {
    expect(bendsFor(EAST)).toEqual([]);
  });

  it('finds the bend of the tutorial route: an extension 35 degrees off', () => {
    const [bend] = bendsFor(EAST + 35);
    expect(bend.triggerId).toBe('ul');
    expect(bend.bendDegrees).toBeCloseTo(35, 0);
    expect(bend.direction).toBe('right');
  });

  it('says which way the line turns', () => {
    const [bend] = bendsFor(EAST - 30);
    expect(bend.bendDegrees).toBeCloseTo(30, 0);
    expect(bend.direction).toBe('left');
  });

  it('treats a bend within the tolerance as straight and one beyond it as a bend, on both sides', () => {
    const inside = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES - 0.5;
    const beyond = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES + 0.5;
    expect(bendsFor(EAST + inside)).toEqual([]);
    expect(bendsFor(EAST - inside)).toEqual([]);
    expect(bendsFor(EAST + beyond)).toHaveLength(1);
    expect(bendsFor(EAST - beyond)).toHaveLength(1);
  });

  it('measures across north (bearings wrap)', () => {
    const north: LatLng = { lat: 60, lng: 11 };
    const ul = getDestinationPoint(north, 6000, 355);
    const points = [point('sp', north, { type: 'sp' }), point('ul', ul, { type: 'ul' })];
    expect(unknownLegBends(points, [extension('e', 'ul', getDestinationPoint(ul, 3000, 5), 0)])[0].bendDegrees).toBeCloseTo(10, 0);
  });

  it('is decided by the first extension waypoint only', () => {
    const first = extensionAt(route, EAST);
    const second = extension('e2', 'ul', getDestinationPoint(first, 2000, 20), 1);
    expect(unknownLegBends(route, [second, first])).toEqual([]);
  });

  it('reports nothing for an unknown-leg point without an extension, or one that starts the route', () => {
    expect(unknownLegBends(route, [])).toEqual([]);
    expect(unknownLegBends([point('ul', START, { type: 'ul' })], [extension('e', 'ul', getDestinationPoint(START, 1000, 10), 0)])).toEqual([]);
  });

  it('ignores the extensions of another point', () => {
    expect(unknownLegBends(route, [extension('e', 'other', getDestinationPoint(route[1], 3000, 10), 0)])).toEqual([]);
  });

  it('reports each bent point, with its place and name', () => {
    const [bend] = bendsFor(EAST + 40);
    expect(bend).toMatchObject({ name: 'ul', lat: route[1].lat, lng: route[1].lng });
  });

  it('gives the same words as the backend', () => {
    expect(unknownLegBendMessage('TP1', 35.2)).toBe(
      'The segment turns 35 degrees at the unknown-leg point "TP1", so contestants can see where it is. '
      + 'Choose a place where the segment runs straight on or curves smoothly.',
    );
    expect(unknownLegBendWarnings(bendsFor(EAST + 40))).toEqual([unknownLegBendMessage('ul', bendsFor(EAST + 40)[0].bendDegrees)]);
  });
});

// A curve from SP to a waypoint 8 km away that bulges to the right, cut at the unknown-leg point, as the editor does.
const curveThroughThePoint = (t: number) => {
  const end = getDestinationPoint(START, 8000, EAST);
  const middle = getDestinationPoint(START, 4000, EAST);
  const control = getDestinationPoint(middle, 1500, EAST + 90);
  const { firstControl, middle: onCurve, secondControl } = splitCurve(START, control, end, t);
  const route = [
    point('sp', START, { type: 'sp' }),
    point('ul', onCurve, { type: 'ul', segmentType: 'curved', controlLat: firstControl.lat, controlLng: firstControl.lng }),
  ];
  return { route, end, control, secondControl, onCurve };
};

describe('unknownLegBends with a curved leg into the point', () => {
  it('uses the tangent of the curve, not its chord', () => {
    const { route, secondControl } = curveThroughThePoint(0.6);
    const chord = getBearing(route[0], route[1]);
    const tangent = inboundBearing(route[0], route[1]);
    expect(Math.abs(getAngleDiff(chord, tangent))).toBeGreaterThan(5);
    // The tangent is the direction of the line the curve is drawn as, which is its last piece's direction
    const justBefore = curvePointAt(START, { lat: route[1].controlLat as number, lng: route[1].controlLng as number }, route[1], 0.999);
    expect(Math.abs(getAngleDiff(getBearing(justBefore, route[1]), tangent))).toBeLessThan(0.5);
    expect(secondControl).toBeDefined();
  });

  it('finds no bend where the curve goes on as the second part of the same curve', () => {
    for (const t of [0.3, 0.6, 0.85]) {
      const { route, end, secondControl } = curveThroughThePoint(t);
      const second = extension('e1', 'ul', end, 0, { segmentType: 'curved', controlLat: secondControl.lat, controlLng: secondControl.lng });
      expect(unknownLegBends(route, [second])).toEqual([]);
    }
  });

  it('finds a bend where the curve is met by a straight extension to the same end', () => {
    const { route, end } = curveThroughThePoint(0.6);
    const [bend] = unknownLegBends(route, [extension('e1', 'ul', end, 0)]);
    expect(bend.bendDegrees).toBeGreaterThan(UNKNOWN_LEG_BEND_TOLERANCE_DEGREES);
  });

  it('finds no bend for a straight extension along the end tangent of the curve', () => {
    const { route } = curveThroughThePoint(0.6);
    const bearing = inboundBearing(route[0], route[1]);
    expect(unknownLegBends(route, [extension('e1', 'ul', getDestinationPoint(route[1], 3000, bearing), 0)])).toEqual([]);
  });

  it('uses the start tangent of a curved extension, not the direction of its chord', () => {
    const { route } = curveThroughThePoint(0.6);
    const bearing = inboundBearing(route[0], route[1]);
    const end = getDestinationPoint(route[1], 3000, bearing + 40);
    // A curve whose control point is on the continuation of the leg starts along it, though it ends 40 degrees off
    const control = getDestinationPoint(route[1], 1500, bearing);
    const curved = extension('e1', 'ul', end, 0, { segmentType: 'curved', controlLat: control.lat, controlLng: control.lng });
    expect(outboundBearing(route[1], curved)).toBeCloseTo(bearing, 6);
    expect(unknownLegBends(route, [curved])).toEqual([]);
    expect(unknownLegBends(route, [{ ...curved, segmentType: 'straight' }])[0].bendDegrees).toBeCloseTo(40, 0);
  });

  it('falls back to the chord for a curve without a control point', () => {
    const { route } = curveThroughThePoint(0.6);
    const withoutControl = { ...route[1], controlLat: undefined, controlLng: undefined };
    expect(inboundBearing(route[0], withoutControl)).toBeCloseTo((getBearing(withoutControl, route[0]) + 180) % 360, 9);
  });
});
