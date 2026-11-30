import { describe, expect, it } from 'vitest';
import type { LatLng, RoutePoint } from '../../types';
import { getBearing, getDistance, getDistanceFromLine } from '../../utils/geoUtils';
import { extensionsOf, unknownLegBends } from './unknownLegBend';
import {
  addChainedPoint,
  asSegmentStart,
  canStartNewSegment,
  chainedPointIds,
  classifyRoute,
  connectAtLeg,
  connectAtWaypoint,
  disconnectSegment,
  LAST_SEGMENT_NOTICE,
  SEGMENT_START_NOTICE,
  segmentMarks,
  segmentsOf,
  settleRoute,
  unconnectedBreakCount,
} from './unknownLegSegments';
import { nearestCurveParameter, curvePointAt } from './curveSplit';
import { createHistory, recordSnapshot, undo, redo, type RouteSnapshot } from './routeHistory';

const point = (id: string, lat: number, lng: number, extra: Partial<RoutePoint> = {}): RoutePoint => ({
  id, name: id, lat, lng, type: 'tp', featureType: 'route_waypoint', segmentType: 'straight', width: 1852, isTiming: true, isPassing: true, ...extra,
});
const secret = (id: string, lat: number, lng: number): RoutePoint => point(id, lat, lng, { type: 'secret', width: 1000 });
const names = (points: RoutePoint[]) => points.map((item) => item.id);

// Segment 1: SP, A, B going east; segment 2: C, FP going east, further north. Not connected yet (half built).
const halfBuilt = (): RoutePoint[] => [
  point('SP', 60, 10, { type: 'sp' }),
  point('A', 60, 10.1),
  point('B', 60, 10.2),
  asSegmentStart(point('C', 60.1, 10.1)),
  point('FP', 60.1, 10.3, { type: 'fp' }),
];

const expectOk = <T extends { kind: string }>(result: T): Extract<T, { kind: 'changed' }> => {
  expect(result.kind).toBe('changed');
  return result as Extract<T, { kind: 'changed' }>;
};

describe('segments of a half-built route', () => {
  it('splits the route at the mark and has no turn-off point yet', () => {
    const segments = segmentsOf(halfBuilt(), []);
    expect(segments.map((segment) => names(segment.points))).toEqual([['SP', 'A', 'B'], ['C', 'FP']]);
    expect(segments.every((segment) => segment.turnOff === null && !segment.connected)).toBe(true);
  });

  it('says there is no leg into the first waypoint of a segment', () => {
    expect(classifyRoute(halfBuilt(), []).legInto).toEqual(['none', 'segment', 'segment', 'none', 'segment']);
  });

  it('counts the breaks, which is what the backend requirement counts', () => {
    expect(unconnectedBreakCount(halfBuilt())).toBe(1);
  });

  it('allows a new segment once the last one has two points', () => {
    expect(canStartNewSegment([point('SP', 60, 10)], [])).toBe(false);
    expect(canStartNewSegment([point('SP', 60, 10), point('A', 60, 10.1)], [])).toBe(true);
    expect(canStartNewSegment(halfBuilt().slice(0, 4), [])).toBe(false);
  });

  it('makes the first waypoint of a segment straight, without a curve into it', () => {
    const start = asSegmentStart(point('C', 1, 1, { segmentType: 'curved', controlLat: 1, controlLng: 2 }));
    expect(start).toMatchObject({ startsNewSegment: true, segmentType: 'straight', controlLat: undefined });
  });
});

describe('choosing where the pilot leaves a straight segment', () => {
  it('puts the point exactly on the leg and makes the rest of the segment its extension', () => {
    const result = expectOk(connectAtLeg(halfBuilt(), [], { lat: 60.0004, lng: 10.15 }));
    expect(names(result.routePoints).slice(0, 2)).toEqual(['SP', 'A']);
    const [, , turnOff] = result.routePoints;
    expect(turnOff.type).toBe('ul');
    expect(turnOff.lat).toBeCloseTo(60, 3);
    expect(turnOff.lng).toBeCloseTo(10.15, 2);
    expect(names(result.routePoints).slice(3)).toEqual(['C', 'FP']);
    expect(extensionsOf(turnOff.id, result.standalonePoints).map((item) => item.id)).toEqual(['B']);
    expect(result.routePoints[3].startsNewSegment).toBeUndefined();
    expect(unconnectedBreakCount(result.routePoints)).toBe(0);
  });

  it('gives the extension waypoints the type the stored route has, in order', () => {
    const route = [...halfBuilt()];
    route.splice(2, 0, point('B0', 60, 10.15));
    const result = expectOk(connectAtLeg(route, [], { lat: 60, lng: 10.05 }));
    const turnOff = result.routePoints[1];
    expect(turnOff.type).toBe('ul');
    expect(result.standalonePoints.map((item) => [item.id, item.type, item.featureType, item.triggerPointId, item.branchSequence]))
      .toEqual([
        ['A', 'dummy', 'dummy_branch_waypoint', turnOff.id, 0],
        ['B0', 'dummy', 'dummy_branch_waypoint', turnOff.id, 1],
        ['B', 'dummy', 'dummy_branch_waypoint', turnOff.id, 2],
      ]);
  });

  it('does not bend the segment at the point', () => {
    const result = expectOk(connectAtLeg(halfBuilt(), [], { lat: 60, lng: 10.15 }));
    expect(unknownLegBends(result.routePoints, result.standalonePoints)).toEqual([]);
  });

  it('refuses a click on the last segment and says why', () => {
    const result = connectAtLeg(halfBuilt(), [], { lat: 60.1, lng: 10.2 });
    expect(result).toEqual({ kind: 'notice', message: LAST_SEGMENT_NOTICE });
  });

  it('refuses a click so close to a waypoint that it is that waypoint', () => {
    expect(connectAtLeg(halfBuilt(), [], { lat: 60, lng: 10.0005 }).kind).toBe('notice');
  });

  it('chooses the place again when the segment is already connected', () => {
    const first = expectOk(connectAtLeg(halfBuilt(), [], { lat: 60, lng: 10.15 }));
    const second = expectOk(connectAtLeg(first.routePoints, first.standalonePoints, { lat: 60, lng: 10.05 }));
    const segments = segmentsOf(second.routePoints, second.standalonePoints);
    expect(segments[0].turnOff?.lng).toBeCloseTo(10.05, 2);
    // The old point stays a vertex of the drawn segment, on the same line
    expect(names(segments[0].extension)).toEqual(['A', first.turnOffId, 'B']);
    expect(second.routePoints.filter((item) => item.type === 'ul')).toHaveLength(1);
  });
});

describe('choosing a curved leg', () => {
  const curved = (): RoutePoint[] => [
    point('SP', 60, 10, { type: 'sp' }),
    point('A', 60, 10.2, { segmentType: 'curved', controlLat: 60.05, controlLng: 10.1 }),
    asSegmentStart(point('C', 60.2, 10.1)),
    point('FP', 60.2, 10.3, { type: 'fp' }),
  ];

  it('cuts the curve there with its shape kept and does not bend the segment', () => {
    const result = expectOk(connectAtLeg(curved(), [], { lat: 60.0375, lng: 10.1 }));
    const turnOff = result.routePoints[1];
    const [extension] = extensionsOf(turnOff.id, result.standalonePoints);
    expect(turnOff.segmentType).toBe('curved');
    expect(extension).toMatchObject({ id: 'A', segmentType: 'curved' });
    expect(unknownLegBends(result.routePoints, result.standalonePoints)).toEqual([]);
    // The point is on the original curve
    const t = nearestCurveParameter({ lat: 60, lng: 10 }, { lat: 60.05, lng: 10.1 }, { lat: 60, lng: 10.2 }, turnOff);
    const onCurve = curvePointAt({ lat: 60, lng: 10 }, { lat: 60.05, lng: 10.1 }, { lat: 60, lng: 10.2 }, t);
    expect(getDistance(onCurve, turnOff)).toBeLessThan(1);
  });

  it('keeps the unknown leg straight whatever the next segment had', () => {
    const route = curved();
    route[2] = { ...route[2], segmentType: 'curved', controlLat: 60.1, controlLng: 10.0 };
    const result = expectOk(connectAtLeg(route, [], { lat: 60.0375, lng: 10.1 }));
    expect(result.routePoints[2]).toMatchObject({ id: 'C', segmentType: 'straight' });
  });
});

describe('choosing an existing waypoint', () => {
  it('makes the waypoint the point and the rest of its segment the extension', () => {
    const result = expectOk(connectAtWaypoint(halfBuilt(), [], 'A'));
    expect(result.routePoints.find((item) => item.id === 'A')?.type).toBe('ul');
    expect(names(extensionsOf('A', result.standalonePoints))).toEqual(['B']);
    expect(names(result.routePoints)).toEqual(['SP', 'A', 'C', 'FP']);
  });

  it('allows the last waypoint of a segment: the point then has no extension', () => {
    const result = expectOk(connectAtWaypoint(halfBuilt(), [], 'B'));
    expect(result.standalonePoints).toEqual([]);
    expect(names(result.routePoints)).toEqual(['SP', 'A', 'B', 'C', 'FP']);
    expect(result.routePoints[2].type).toBe('ul');
    expect(unknownLegBends(result.routePoints, result.standalonePoints)).toEqual([]);
  });

  it('refuses the first waypoint of a segment and any waypoint of the last segment', () => {
    expect(connectAtWaypoint(halfBuilt(), [], 'SP')).toEqual({ kind: 'notice', message: SEGMENT_START_NOTICE });
    expect(connectAtWaypoint(halfBuilt(), [], 'FP')).toEqual({ kind: 'notice', message: LAST_SEGMENT_NOTICE });
    expect(connectAtWaypoint(halfBuilt(), [], 'C')).toEqual({ kind: 'notice', message: LAST_SEGMENT_NOTICE });
  });

  it('turns hidden gates after the point into hidden-gate extension waypoints, in their place', () => {
    const route = [...halfBuilt()];
    route.splice(2, 0, secret('S1', 60, 10.15));
    const result = expectOk(connectAtWaypoint(route, [], 'A'));
    expect(result.standalonePoints.map((item) => [item.id, item.wasHiddenGate])).toEqual([['S1', true], ['B', undefined]]);
    expect(result.note).toContain('hidden gate');
  });
});

describe('connecting several segments', () => {
  const three = (): RoutePoint[] => [
    point('SP', 60, 10, { type: 'sp' }), point('A', 60, 10.1),
    asSegmentStart(point('C', 60.1, 10.1)), point('D', 60.1, 10.2),
    asSegmentStart(point('E', 60.2, 10.1)), point('FP', 60.2, 10.2, { type: 'fp' }),
  ];

  it('connects each segment to the next, in any order', () => {
    const first = expectOk(connectAtWaypoint(three(), [], 'D'));
    const second = expectOk(connectAtWaypoint(first.routePoints, first.standalonePoints, 'A'));
    expect(names(second.routePoints)).toEqual(['SP', 'A', 'C', 'D', 'E', 'FP']);
    expect(second.routePoints.filter((item) => item.type === 'ul').map((item) => item.id)).toEqual(['A', 'D']);
    expect(unconnectedBreakCount(second.routePoints)).toBe(0);
    expect(segmentsOf(second.routePoints, second.standalonePoints).map((segment) => segment.connected)).toEqual([true, true, false]);
  });
});

describe('taking a connection back', () => {
  it('restores the segment, the next one is marked as not connected, hidden gates of the unknown leg are gone', () => {
    const connected = expectOk(connectAtWaypoint(halfBuilt(), [], 'A'));
    const withGate = [...connected.routePoints];
    withGate.splice(2, 0, secret('S2', 60.05, 10.1));
    const undone = expectOk(disconnectSegment(withGate, connected.standalonePoints, 'A'));
    expect(names(undone.routePoints)).toEqual(['SP', 'A', 'B', 'C', 'FP']);
    expect(undone.routePoints[1].type).toBe('tp');
    expect(undone.routePoints[3].startsNewSegment).toBe(true);
    expect(undone.standalonePoints).toEqual([]);
    expect(undone.note).toContain('hidden gate');
  });

  it('brings a hidden gate of the extension back as a hidden gate', () => {
    const route = [...halfBuilt()];
    route.splice(2, 0, secret('S1', 60, 10.15));
    const connected = expectOk(connectAtWaypoint(route, [], 'A'));
    const undone = expectOk(disconnectSegment(connected.routePoints, connected.standalonePoints, 'A'));
    expect(undone.routePoints.find((item) => item.id === 'S1')).toMatchObject({ type: 'secret', width: 1000 });
  });
});

describe('a route stored before the segments were a notion', () => {
  // SP, TP1 (unknown-leg point) with extension EXT1, EXT2, TP2, FP: the true route leaves TP1 for TP2.
  const stored = (): { routePoints: RoutePoint[]; standalonePoints: RoutePoint[] } => ({
    routePoints: [
      point('SP', 60, 10, { type: 'sp' }), point('TP1', 60, 10.1, { type: 'ul' }), point('TP2', 60.1, 10.1), point('FP', 60.1, 10.3, { type: 'fp' }),
    ],
    standalonePoints: [
      point('EXT1', 60, 10.15, { type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId: 'TP1', branchSequence: 0 }),
      point('EXT2', 60.01, 10.2, { type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId: 'TP1', branchSequence: 1 }),
    ],
  });

  it('opens as its segments and its unknown legs', () => {
    const { routePoints, standalonePoints } = stored();
    const segments = segmentsOf(routePoints, standalonePoints);
    expect(segments.map((segment) => names(segment.points))).toEqual([['SP', 'TP1'], ['TP2', 'FP']]);
    expect(names(segments[0].extension)).toEqual(['EXT1', 'EXT2']);
    expect(segments[0]).toMatchObject({ connected: true });
    expect(classifyRoute(routePoints, standalonePoints).legInto).toEqual(['none', 'segment', 'unknown', 'segment']);
  });

  it('maps back to the same stored route when taken back and connected at the same waypoint', () => {
    const { routePoints, standalonePoints } = stored();
    const undone = expectOk(disconnectSegment(routePoints, standalonePoints, 'TP1'));
    expect(names(undone.routePoints)).toEqual(['SP', 'TP1', 'EXT1', 'EXT2', 'TP2', 'FP']);
    const again = expectOk(connectAtWaypoint(undone.routePoints, undone.standalonePoints, 'TP1'));
    expect(names(again.routePoints)).toEqual(['SP', 'TP1', 'TP2', 'FP']);
    expect(again.standalonePoints.map((item) => [item.id, item.triggerPointId, item.branchSequence])).toEqual([
      ['EXT1', 'TP1', 0], ['EXT2', 'TP1', 1],
    ]);
  });
});

describe('more than one unknown leg in a row', () => {
  const connected = () => expectOk(connectAtWaypoint(halfBuilt(), [], 'A'));

  it('adds a point on the unknown leg, exactly on it', () => {
    const base = connected();
    const result = expectOk(addChainedPoint(base.routePoints, base.standalonePoints, { lat: 60.05, lng: 10.1 }));
    expect(names(result.routePoints)).toEqual(['SP', 'A', result.turnOffId, 'C', 'FP']);
    const chained = result.routePoints[2];
    expect(chained.type).toBe('ul');
    expect(getDistanceFromLine(chained, base.routePoints[1], base.routePoints[2])).toBeLessThan(1);
    expect(chainedPointIds(result.routePoints)).toEqual(new Set([chained.id]));
    expect(extensionsOf(chained.id, result.standalonePoints)).toEqual([]);
  });

  it('keeps the connection one connection: the next segment still starts after both points', () => {
    const base = connected();
    const result = expectOk(addChainedPoint(base.routePoints, base.standalonePoints, { lat: 60.05, lng: 10.1 }));
    const [first, second] = segmentsOf(result.routePoints, result.standalonePoints);
    expect(first.connection.map((item) => item.type)).toEqual(['ul']);
    expect(names(second.points)).toEqual(['C', 'FP']);
    expect(classifyRoute(result.routePoints, result.standalonePoints).legInto).toEqual(['none', 'segment', 'unknown', 'unknown', 'segment']);
  });

  it('adds any number', () => {
    let state = connected();
    for (let count = 0; count < 3; count += 1) {
      state = expectOk(addChainedPoint(state.routePoints, state.standalonePoints, { lat: 60.01 + count * 0.02, lng: 10.1 }));
    }
    expect(chainedPointIds(state.routePoints).size).toBe(3);
  });

  it('keeps a hidden gate on the part of the unknown leg it is on', () => {
    const base = connected();
    const route = [...base.routePoints];
    route.splice(2, 0, secret('S', 60.08, 10.1));
    const result = expectOk(addChainedPoint(route, base.standalonePoints, { lat: 60.03, lng: 10.1 }));
    expect(names(result.routePoints)).toEqual(['SP', 'A', result.turnOffId, 'S', 'C', 'FP']);
  });

  it('says where to click when there is no unknown leg yet', () => {
    expect(addChainedPoint(halfBuilt(), [], { lat: 60, lng: 10 }).kind).toBe('notice');
  });

  it('does not count a point after a hidden gate that follows a segment as chained', () => {
    const route = [point('SP', 60, 10, { type: 'sp' }), point('A', 60, 10.1, { type: 'ul' }), secret('S', 60.05, 10.1), point('C', 60.1, 10.1), point('FP', 60.1, 10.2, { type: 'fp' })];
    expect(chainedPointIds(route).size).toBe(0);
  });
});

describe('moving the points of a segment that carries a turn-off', () => {
  const base = () => expectOk(connectAtWaypoint(
    [point('SP', 60, 10, { type: 'sp' }), point('A', 60, 10.1), point('B', 60, 10.3), asSegmentStart(point('C', 60.2, 10.1)), point('FP', 60.2, 10.4, { type: 'fp' })],
    [],
    'A',
  ));
  const before = () => {
    const { routePoints, standalonePoints } = base();
    // A is at a quarter of the way from SP to B? put the turn-off in the middle of SP-B instead
    return { routePoints, standalonePoints };
  };
  const middle = () => {
    const connected = expectOk(connectAtLeg(
      [point('SP', 60, 10, { type: 'sp' }), point('B', 60, 10.3), asSegmentStart(point('C', 60.2, 10.1)), point('FP', 60.2, 10.4, { type: 'fp' })],
      [],
      { lat: 60, lng: 10.15 },
    ));
    return { routePoints: connected.routePoints, standalonePoints: connected.standalonePoints };
  };

  it('leaves a route in which nothing moved as it is', () => {
    const state = middle();
    const settled = settleRoute(state, state);
    expect(settled.routePoints).toBe(state.routePoints);
    expect(settled.standalonePoints).toBe(state.standalonePoints);
  });

  it('keeps the turn-off in proportion on the leg when the waypoint before it moves', () => {
    const state = middle();
    const turnOffBefore = state.routePoints[1];
    const moved = { ...state, routePoints: state.routePoints.map((item) => (item.id === 'SP' ? { ...item, lat: 59.9, lng: 9.9 } : item)) };
    const settled = settleRoute(state, moved);
    const turnOff = settled.routePoints[1];
    expect(turnOff.lat).not.toBe(turnOffBefore.lat);
    expect(unknownLegBends(settled.routePoints, settled.standalonePoints)).toEqual([]);
    const sp = settled.routePoints[0];
    const extension = settled.standalonePoints[0];
    expect(getDistanceFromLine(turnOff, sp, extension)).toBeLessThan(1);
    expect(getDistance(sp, turnOff) / getDistance(sp, extension)).toBeCloseTo(0.5, 1);
  });

  it('keeps it on the leg when the first extension waypoint moves', () => {
    const state = middle();
    const moved = { ...state, standalonePoints: state.standalonePoints.map((item) => ({ ...item, lat: 60.1, lng: 10.4 })) };
    const settled = settleRoute(state, moved);
    expect(unknownLegBends(settled.routePoints, settled.standalonePoints)).toEqual([]);
    expect(getBearing(settled.routePoints[0], settled.routePoints[1])).toBeCloseTo(getBearing(settled.routePoints[0], settled.standalonePoints[0]), 1);
  });

  it('lets the turn-off slide along the leg when it is dragged off it', () => {
    const state = middle();
    const dragged = { ...state, routePoints: state.routePoints.map((item) => (item.type === 'ul' ? { ...item, lat: 60.05, lng: 10.2 } : item)) };
    const settled = settleRoute(state, dragged);
    expect(settled.routePoints[1].lat).toBeCloseTo(60, 3);
    expect(settled.routePoints[1].lng).toBeCloseTo(10.2, 2);
  });

  it('keeps a turn-off on a curve on the curve when the end of the curve moves', () => {
    const start = [
      point('SP', 60, 10, { type: 'sp' }),
      point('B', 60, 10.2, { segmentType: 'curved', controlLat: 60.05, controlLng: 10.1 }),
      asSegmentStart(point('C', 60.2, 10.1)),
      point('FP', 60.2, 10.3, { type: 'fp' }),
    ];
    const connected = expectOk(connectAtLeg(start, [], { lat: 60.0375, lng: 10.1 }));
    const state = { routePoints: connected.routePoints, standalonePoints: connected.standalonePoints };
    const moved = { ...state, standalonePoints: state.standalonePoints.map((item) => ({ ...item, lat: 59.98, lng: 10.25 })) };
    const settled = settleRoute(state, moved);
    expect(unknownLegBends(settled.routePoints, settled.standalonePoints)).toEqual([]);
    expect(settled.routePoints[1].segmentType).toBe('curved');
  });

  it('lets a turn-off on a curve slide along the curve when it is dragged the way the editor drags it', () => {
    const start = [
      point('SP', 60, 10, { type: 'sp' }),
      point('B', 60, 10.2, { segmentType: 'curved', controlLat: 60.05, controlLng: 10.1 }),
      asSegmentStart(point('C', 60.2, 10.1)),
      point('FP', 60.2, 10.3, { type: 'fp' }),
    ];
    const connected = expectOk(connectAtLeg(start, [], { lat: 60.0375, lng: 10.1 }));
    const state = { routePoints: connected.routePoints, standalonePoints: connected.standalonePoints };
    // The drag carries the handles of the curves into and out of the point along with it (useDragHandlers)
    const dLat = -0.02;
    const dLng = 0.03;
    const dragged = {
      routePoints: state.routePoints.map((item) => (item.type === 'ul'
        ? { ...item, lat: item.lat + dLat, lng: item.lng + dLng, controlLat: (item.controlLat as number) + dLat, controlLng: (item.controlLng as number) + dLng }
        : item)),
      standalonePoints: state.standalonePoints.map((item) => ({
        ...item, controlLat: (item.controlLat as number) + dLat, controlLng: (item.controlLng as number) + dLng,
      })),
    };
    const settled = settleRoute(state, dragged);
    const turnOff = settled.routePoints[1];
    // On the curve the segment had: the curve through SP, the point and B is still that curve
    const original = { lat: 60.05, lng: 10.1 };
    const t = nearestCurveParameter(start[0], original, start[1], turnOff);
    const onCurve = curvePointAt(start[0], original, start[1], t);
    expect(getDistance(turnOff, onCurve)).toBeLessThan(1);
    expect(unknownLegBends(settled.routePoints, settled.standalonePoints)).toEqual([]);
  });

  it('removes the hidden gates of the unknown leg when its point moves along the segment', () => {
    const state = middle();
    const routePoints = [...state.routePoints];
    routePoints.splice(2, 0, secret('G', 60.1, 10.12));
    const withGate = { routePoints, standalonePoints: state.standalonePoints };
    const moved = { ...withGate, standalonePoints: withGate.standalonePoints.map((item) => ({ ...item, lat: 60, lng: 10.5 })) };
    const settled = settleRoute(withGate, moved);
    expect(settled.removedGates.map((item) => item.id)).toEqual(['G']);
    expect(settled.routePoints.some((item) => item.id === 'G')).toBe(false);
  });

  it('removes the hidden gates when only the point is dragged and stays on the straight leg', () => {
    // A segment along a meridian, so that a point dragged along it is exactly on the leg already (the early return)
    const connected = expectOk(connectAtLeg(
      [point('SP', 60, 10, { type: 'sp' }), point('B', 60.3, 10), asSegmentStart(point('C', 60.3, 10.2)), point('FP', 60.3, 10.4, { type: 'fp' })],
      [],
      { lat: 60.15, lng: 10 },
    ));
    const routePoints = [...connected.routePoints];
    routePoints.splice(2, 0, secret('G', 60.2, 10.1));
    const withGate = { routePoints, standalonePoints: connected.standalonePoints };
    const dragged = { ...withGate, routePoints: withGate.routePoints.map((item) => (item.type === 'ul' ? { ...item, lat: 60.2, lng: 10 } : item)) };
    const settled = settleRoute(withGate, dragged);
    expect(settled.removedGates.map((item) => item.id)).toEqual(['G']);
  });

  it('removes only the hidden gates of the leg that changed when the point has a chained point after it', () => {
    const state = middle();
    const routePoints = [...state.routePoints];
    // SP, P, H (hidden), X (chained), G (hidden), C, FP
    routePoints.splice(2, 0, secret('H', 60.05, 10.12), point('X', 60.1, 10.2, { type: 'ul' }), secret('G', 60.15, 10.15));
    const chain = { routePoints, standalonePoints: state.standalonePoints };
    const moved = { ...chain, standalonePoints: chain.standalonePoints.map((item) => ({ ...item, lat: 60, lng: 10.5 })) };
    const settled = settleRoute(chain, moved);
    expect(settled.removedGates.map((item) => item.id)).toEqual(['H']);
    expect(settled.routePoints.some((item) => item.id === 'G')).toBe(true);
  });

  it('removes a mark that no longer means anything', () => {
    const state = { routePoints: [asSegmentStart(point('SP', 60, 10, { type: 'sp' })), point('FP', 60, 10.1, { type: 'fp' })], standalonePoints: [] };
    expect(settleRoute(null, state).routePoints[0].startsNewSegment).toBeUndefined();
    const connected = base();
    const stale = { ...connected, routePoints: connected.routePoints.map((item) => (item.id === 'C' ? { ...item, startsNewSegment: true } : item)) };
    expect(settleRoute(null, stale).routePoints.find((item) => item.id === 'C')?.startsNewSegment).toBeUndefined();
    void before;
  });
});

describe('undoing a move of the points next to an unknown-leg point', () => {
  // A curved segment SP-B with the unknown-leg point on the curve, a hidden gate on the unknown leg
  const curved = () => {
    const start = [
      point('SP', 60, 10, { type: 'sp' }),
      point('B', 60, 10.2, { segmentType: 'curved', controlLat: 60.05, controlLng: 10.1 }),
      asSegmentStart(point('C', 60.2, 10.1)),
      point('FP', 60.2, 10.3, { type: 'fp' }),
    ];
    const connected = expectOk(connectAtLeg(start, [], { lat: 60.0375, lng: 10.1 }));
    const routePoints = [...connected.routePoints];
    routePoints.splice(2, 0, secret('G', 60.1, 10.12));
    return { routePoints, standalonePoints: connected.standalonePoints };
  };
  const snapshot = (state: { routePoints: RoutePoint[]; standalonePoints: RoutePoint[] }): RouteSnapshot => (
    { ...state, gates: [], observationMarkers: [], polygons: [] }
  );
  // What the editor does for a change of the points: settle against the state before it (a drag arrives as many changes)
  const settledDrag = (from: ReturnType<typeof curved>, steps: Array<Partial<RoutePoint>>) => {
    let state = from;
    steps.forEach((patch) => {
      const moved = { ...state, standalonePoints: state.standalonePoints.map((item, index) => (index === 0 ? { ...item, ...patch } : item)) };
      const settled = settleRoute(state, moved);
      state = { routePoints: settled.routePoints, standalonePoints: settled.standalonePoints };
    });
    return state;
  };

  it('puts back the route exactly as it was, the unknown-leg point and the hidden gate included', () => {
    const before = curved();
    const after = settledDrag(before, [{ lat: 59.99, lng: 10.22 }, { lat: 59.97, lng: 10.25 }, { lat: 59.96, lng: 10.27 }]);
    // The drag moved the point along with the waypoint and took the hidden gate with it
    expect(after.routePoints.some((item) => item.id === 'G')).toBe(false);
    expect(after.routePoints[1].lat).not.toBe(before.routePoints[1].lat);

    let history = createHistory(snapshot(before));
    history = recordSnapshot(history, snapshot(after), { key: 'gesture-1' });
    const undone = undo(history).present.snapshot;
    expect(undone.routePoints).toEqual(before.routePoints);
    expect(undone.standalonePoints).toEqual(before.standalonePoints);
    // ... and redo puts back the dragged route exactly as well
    const redone = redo(undo(history)).present.snapshot;
    expect(redone.routePoints).toEqual(after.routePoints);
    expect(redone.standalonePoints).toEqual(after.standalonePoints);
  });

  it('is not settled again: a restored route is the reference of the settling, so nothing moves', () => {
    const before = curved();
    const after = settledDrag(before, [{ lat: 59.99, lng: 10.22 }, { lat: 59.96, lng: 10.27 }]);
    const settledOnRestore = settleRoute(before, before);
    expect(settledOnRestore.routePoints).toBe(before.routePoints);
    expect(settledOnRestore.standalonePoints).toBe(before.standalonePoints);
    expect(settledOnRestore.removedGates).toEqual([]);
    // What went wrong: settling the restored route against the route it replaces reads the undo as a move of the
    // waypoints and puts the unknown-leg point at the place it had on the dragged route
    const wrong = settleRoute(after, before);
    expect(wrong.routePoints).not.toEqual(before.routePoints);
  });
});

describe('choosing a waypoint past the unknown-leg point', () => {
  it('chooses the place again at that waypoint', () => {
    const route = [point('SP', 60, 10, { type: 'sp' }), point('A', 60, 10.1), point('B', 60, 10.2), point('B2', 60.05, 10.3), asSegmentStart(point('C', 60.1, 10.1)), point('FP', 60.1, 10.3, { type: 'fp' })];
    const first = expectOk(connectAtWaypoint(route, [], 'A'));
    expect(extensionsOf('A', first.standalonePoints).map((item) => item.id)).toEqual(['B', 'B2']);
    const again = expectOk(connectAtWaypoint(first.routePoints, first.standalonePoints, 'B'));
    expect(names(again.routePoints)).toEqual(['SP', 'A', 'B', 'C', 'FP']);
    expect(again.routePoints.find((item) => item.id === 'B')?.type).toBe('ul');
    expect(again.routePoints.find((item) => item.id === 'A')?.type).toBe('tp');
    expect(extensionsOf('B', again.standalonePoints).map((item) => item.id)).toEqual(['B2']);
    expect(again.standalonePoints.some((item) => item.id === 'A')).toBe(false);
  });
});

describe('where the segments begin and end', () => {
  it('marks the first and the last point of each segment of a half-built route', () => {
    expect([...segmentMarks(halfBuilt(), [])]).toEqual([
      ['SP', { role: 'start', segment: 1 }],
      ['B', { role: 'end', segment: 1 }],
      ['C', { role: 'start', segment: 2 }],
      ['FP', { role: 'end', segment: 2 }],
    ]);
  });

  it('ends a connected segment at the last point past the unknown-leg point, or at the point itself', () => {
    const past = expectOk(connectAtLeg(halfBuilt(), [], { lat: 60.0004, lng: 10.15 }));
    const marks = segmentMarks(past.routePoints, past.standalonePoints);
    expect(marks.get('B')).toEqual({ role: 'end', segment: 1 });
    expect(marks.get(past.turnOffId)).toBeUndefined();
    const atEnd = expectOk(connectAtWaypoint(halfBuilt(), [], 'B'));
    expect(segmentMarks(atEnd.routePoints, atEnd.standalonePoints).get('B')).toEqual({ role: 'end', segment: 1 });
  });
});

export type { LatLng };
