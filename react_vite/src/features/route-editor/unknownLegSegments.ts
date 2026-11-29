import type { LatLng, RoutePoint } from '../../types';
import { getBearing, getDistance, getDistanceFromLine, getIntermediatePoint, getAngleDiff, toRad } from '../../utils/geoUtils';
import { hasControl } from './curveControl';
import { curvePointAt, joinCurveRun, MIN_CURVE_END_FRACTION, nearestCurveParameter, splitCurve } from './curveSplit';
import { extensionsOf } from './unknownLegBend';

// 2.A5 as the route editor builds it: SEGMENTS connected by UNKNOWN LEGS.
//
// The contestants get a map with segments drawn on it (a segment is a run of legs, straight or curved) and photos. The
// pilot follows a segment, recognises a photo's feature, turns onto that photo's course and flies it, off any drawn
// segment, until they reach the start of the next segment or recognise the next photo and take its course. An unknown leg
// is always one straight leg, defined by one course. The pilot only knows that the unknown-leg point is somewhere along
// the segment: anywhere from just after the last regular gate to the end of the drawn segment.
//
// The organiser draws the segments first, then clicks on each segment (except the last) where the pilot leaves it.
//
// WHAT IS STORED (unchanged, so scoring, flight orders, the live map and older routes are unaffected) is the TRUE route,
// one ordered list of waypoints, in which the waypoints where the pilot leaves a segment have the point type "ul", and
// each such point's extension: dummy-branch waypoints (standalone points in the editor) that carry on the drawn segment
// past the point. The mapping, in both directions:
//
//   segment k  =  the true waypoints from the first one after the previous unknown-leg point(s) up to and including its
//                 unknown-leg point P, followed by P's extension waypoints (in branch order). The drawn segment is that
//                 whole run; P lies on it, so the segment does not bend at P.
//   the unknown legs  =  the true route from P to the first waypoint of segment k+1, through any further ("chained")
//                 unknown-leg points and any hidden gates between. Each leg of it is straight. A chained point lies on no
//                 drawn segment, so it needs no extension and the contestants' map does not show it.
//
// A route that is only half built (segments drawn, the places where the pilot leaves them not yet chosen) is held and
// stored as the same ordered list, in which the first waypoint of a segment that is not connected to the one before it is
// marked startsNewSegment. There is no leg between the two; the mark is removed when the segments are connected. The
// compatibility check counts the marks (a requirement of the task), so a half-built route is saved and reopened as it is
// and the guide shows the connecting step as unmet.

export const NOT_ON_A_SEGMENT_NOTICE = 'Click on a segment, where the pilot leaves it.';
export const LAST_SEGMENT_NOTICE = 'The last segment ends at FP: the pilot does not leave it. Click on one of the earlier segments.';
export const SEGMENT_START_NOTICE = 'That is where the segment begins. Click further along it: the pilot leaves the segment after its first point.';
export const TOO_CLOSE_TO_POINT_NOTICE = 'Too close to the waypoint. Click the waypoint itself to leave the segment there.';
export const NOT_ON_AN_UNKNOWN_LEG_NOTICE = 'Click on an unknown leg (dashed) to add a further unknown-leg point to it.';
export const NEW_SEGMENT_PROMPT = 'Start a new segment: click the map where it begins. There is no leg between the two segments.';
export const DRAWING_SEGMENT_PROMPT = 'Click the map to place the next waypoint of the segment. Click Start a new segment when it is done.';
export const NOT_A_SEGMENT_FOR_CHAIN_NOTICE = 'That is an unknown leg. To choose where the pilot leaves a segment, use the step Connect the segments.';
export const ALREADY_THE_POINT_NOTICE = 'The pilot already leaves this segment there.';

// A click this close to the end of a leg (as a fraction of it) is taken for a click on the waypoint, and refused.
const MIN_END_FRACTION = MIN_CURVE_END_FRACTION;

export interface Segment {
  index: number;
  // The segment's route points in order. When the segment is connected its last one is the unknown-leg point.
  points: RoutePoint[];
  // The unknown-leg point where the pilot leaves the segment: null while the segment is not connected to the next one.
  turnOff: RoutePoint | null;
  // The drawn segment goes on past the point along these (dummy-branch waypoints, in order). May be none.
  extension: RoutePoint[];
  // The route points between the unknown-leg point and the next segment's first point: further unknown-leg points and
  // hidden gates, in order.
  connection: RoutePoint[];
  // The next segment is connected to this one.
  connected: boolean;
}

// What each route point is in the route: the segment it belongs to, and whether the leg that arrives at it is a leg of
// the segment, an unknown leg, or none (the first waypoint of a segment that is not connected to the one before).
export type LegKind = 'segment' | 'unknown' | 'none';

export interface Classified {
  segments: Segment[];
  // Per route point (same index): the index of the segment it belongs to (a point of a connection belongs to the segment
  // it leaves) and the kind of the leg that arrives at it ('none' for the first point).
  segmentOf: number[];
  legInto: LegKind[];
}

export const classifyRoute = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): Classified => {
  const segments: Segment[] = [];
  const segmentOf: number[] = [];
  const legInto: LegKind[] = [];
  let current: Segment | null = null;
  let inConnection = false;
  routePoints.forEach((point, index) => {
    if (current && inConnection && (point.type === 'secret' || point.type === 'ul')) {
      current.connection.push(point);
      segmentOf.push(current.index);
      legInto.push('unknown');
      return;
    }
    const connectedLeg = current !== null && inConnection;
    if (!current || inConnection || point.startsNewSegment) {
      if (current && connectedLeg) current.connected = true;
      current = {
        index: segments.length, points: [], turnOff: null, extension: [], connection: [], connected: false,
      };
      segments.push(current);
      inConnection = false;
    }
    legInto.push(index === 0 ? 'none' : connectedLeg ? 'unknown' : point.startsNewSegment ? 'none' : 'segment');
    segmentOf.push(current.index);
    current.points.push(point);
    if (point.type === 'ul') {
      current.turnOff = point;
      current.extension = extensionsOf(point.id, standalonePoints);
      inConnection = true;
    }
  });
  return { segments, segmentOf, legInto };
};

export const segmentsOf = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): Segment[] => (
  classifyRoute(routePoints, standalonePoints).segments
);

// The unknown-leg points that lie on no drawn segment: those that come after another unknown-leg point (hidden gates do
// not count). The same rule as display.services.unknown_leg_bend.chained_unknown_legs.
export const chainedPointIds = (routePoints: RoutePoint[]): Set<string> => {
  const ids = new Set<string>();
  let previousType: string | null = null;
  routePoints.forEach((point) => {
    if (point.type === 'secret' || point.type === 'dummy') return;
    if (point.type === 'ul' && previousType === 'ul') ids.add(point.id);
    previousType = point.type;
  });
  return ids;
};

// How many segments are not yet connected to the next one (the backend's unconnected_segment_break fact).
export const unconnectedBreakCount = (routePoints: RoutePoint[]): number => routePoints.filter((point) => point.startsNewSegment).length;

// ---- Where a segment begins and ends -----------------------------------------------------------------------------------

export interface SegmentMark {
  role: 'start' | 'end';
  // The segment's number as the user counts them: 1, 2, ...
  segment: number;
}

// The first and the last point of each segment as the contestants see it, by point id (route points and the points past an
// unknown-leg point alike). The last point of a connected segment is its last point past the unknown-leg point, or the
// unknown-leg point itself when the pilot leaves at the end of the drawn segment.
export const segmentMarks = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): Map<string, SegmentMark> => {
  const marks = new Map<string, SegmentMark>();
  segmentsOf(routePoints, standalonePoints).forEach((segment) => {
    const drawn = [...segment.points, ...segment.extension];
    if (drawn.length === 0) return;
    marks.set(drawn[0].id, { role: 'start', segment: segment.index + 1 });
    if (drawn.length > 1) marks.set(drawn[drawn.length - 1].id, { role: 'end', segment: segment.index + 1 });
  });
  return marks;
};

// ---- Starting a segment ---------------------------------------------------------------------------------------------

// A segment needs a point to leave it by, so the next one can only be started after the current last one has two points.
export const canStartNewSegment = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): boolean => {
  const segments = segmentsOf(routePoints, standalonePoints);
  const last = segments[segments.length - 1];
  return !!last && last.connection.length === 0 && last.points.length >= 2 && last.turnOff === null;
};

// The first waypoint of a new segment: no leg arrives at it (so it is neither curved nor a time gate that leg ends).
export const asSegmentStart = (point: RoutePoint): RoutePoint => ({
  ...point, startsNewSegment: true, segmentType: 'straight', controlLat: undefined, controlLng: undefined,
});

// ---- Distances ------------------------------------------------------------------------------------------------------

const CURVE_PIECES = 20;

const legDistance = (from: LatLng, to: RoutePoint, click: LatLng): number => {
  if (to.segmentType === 'curved' && hasControl(to)) {
    const control = { lat: to.controlLat, lng: to.controlLng };
    let nearest = Infinity;
    let previous: LatLng = from;
    for (let step = 1; step <= CURVE_PIECES; step += 1) {
      const next = curvePointAt(from, control, to, step / CURVE_PIECES);
      nearest = Math.min(nearest, getDistanceFromLine(click, previous, next));
      previous = next;
    }
    return nearest;
  }
  return getDistanceFromLine(click, from, to);
};

// The fraction of the straight leg from [from] to [to] where the click is nearest.
const straightFraction = (from: LatLng, to: LatLng, click: LatLng): number => {
  const length = getDistance(from, to);
  if (length === 0) return 0;
  const along = getDistance(from, click) * Math.cos(toRad(getAngleDiff(getBearing(from, click), getBearing(from, to))));
  return Math.max(0, Math.min(1, along / length));
};

// ---- Connecting ----------------------------------------------------------------------------------------------------

export type SegmentChange =
  | { kind: 'notice'; message: string }
  | {
    kind: 'changed';
    routePoints: RoutePoint[];
    standalonePoints: RoutePoint[];
    // The unknown-leg point that was made (or the one that was removed, for disconnect).
    turnOffId: string;
    // What the change took away or turned, for the editor to tell the user. Empty when nothing.
    note?: string;
  };

const SECRET_WIDTH = 1000;
const POINT_WIDTH = 1852;

const asExtension = (point: RoutePoint, trigger: RoutePoint, sequence: number): RoutePoint => ({
  ...point,
  name: `${trigger.name}-D${sequence + 1}`,
  type: 'dummy',
  featureType: 'dummy_branch_waypoint',
  triggerPointId: trigger.id,
  branchSequence: sequence,
  isTiming: false,
  isPassing: true,
  startsNewSegment: undefined,
  // A hidden gate on the part of the segment the pilot does not fly is not flown any more, but keeps its place on the line
  wasHiddenGate: point.type === 'secret' || point.wasHiddenGate ? true : undefined,
});

const asRoutePoint = (point: RoutePoint): RoutePoint => {
  const hidden = !!point.wasHiddenGate;
  return {
    ...point,
    type: hidden ? 'secret' : 'tp',
    featureType: 'route_waypoint',
    triggerPointId: null,
    branchSequence: null,
    isTiming: true,
    isPassing: true,
    width: hidden ? SECRET_WIDTH : point.width || POINT_WIDTH,
    wasHiddenGate: undefined,
  };
};

// The route with the segment's turn-off taken back: its unknown-leg point is an ordinary waypoint again, its extension
// waypoints are route waypoints of the segment (hidden gates that were on it are hidden gates again), and the unknown legs
// from it (chained points, hidden gates on them) are gone: the next segment is marked as not connected.
export const disconnectSegment = (
  routePoints: RoutePoint[],
  standalonePoints: RoutePoint[],
  turnOffId: string,
): SegmentChange => {
  const { segments } = classifyRoute(routePoints, standalonePoints);
  const segment = segments.find((item) => item.turnOff?.id === turnOffId);
  if (!segment || !segment.connected) return { kind: 'notice', message: NOT_ON_A_SEGMENT_NOTICE };
  const turnOff = segment.turnOff as RoutePoint;
  const start = routePoints.findIndex((point) => point.id === segment.points[0].id);
  const end = start + segment.points.length - 1;
  const nextFirstIndex = end + segment.connection.length + 1;
  const restored = [
    ...segment.points.slice(0, -1),
    { ...turnOff, type: 'tp' as const, unknownLegHeading: undefined },
    ...segment.extension.map(asRoutePoint),
  ];
  const nextRoutePoints = [
    ...routePoints.slice(0, start),
    ...restored,
    asSegmentStart(routePoints[nextFirstIndex]),
    ...routePoints.slice(nextFirstIndex + 1),
  ];
  const extensionIds = new Set(segment.extension.map((point) => point.id));
  const droppedGates = segment.connection.filter((point) => point.type === 'secret').length;
  return {
    kind: 'changed',
    routePoints: nextRoutePoints,
    standalonePoints: standalonePoints.filter((point) => !extensionIds.has(point.id)),
    turnOffId,
    note: droppedGates > 0 ? `${droppedGates === 1 ? 'A hidden gate' : `${droppedGates} hidden gates`} on the unknown leg ${droppedGates === 1 ? 'was' : 'were'} removed.` : undefined,
  };
};

// Makes [turnOff] the point where the pilot leaves [segment] (not connected): the route points of the segment after it
// become its extension, and the next segment is connected to it.
const connectSegmentAt = (
  routePoints: RoutePoint[],
  standalonePoints: RoutePoint[],
  segment: Segment,
  head: RoutePoint[],
  turnOff: RoutePoint,
  tail: RoutePoint[],
): SegmentChange => {
  const start = routePoints.findIndex((point) => point.id === segment.points[0].id);
  const end = start + segment.points.length - 1;
  const nextFirst = routePoints[end + 1];
  // The unknown leg to the next segment is one straight leg: the first point of the next segment has no curve into it
  const connectedNextFirst: RoutePoint = {
    ...nextFirst, startsNewSegment: undefined, segmentType: 'straight', controlLat: undefined, controlLng: undefined,
  };
  const extension = tail.map((point, index) => asExtension(point, turnOff, index));
  const hiddenInTail = tail.filter((point) => point.type === 'secret').length;
  return {
    kind: 'changed',
    routePoints: [...routePoints.slice(0, start), ...head, connectedNextFirst, ...routePoints.slice(end + 2)],
    standalonePoints: [...standalonePoints, ...extension],
    turnOffId: turnOff.id,
    note: hiddenInTail > 0
      ? `${hiddenInTail === 1 ? 'A hidden gate' : `${hiddenInTail} hidden gates`} after the point ${hiddenInTail === 1 ? 'is' : 'are'} no longer flown and ${hiddenInTail === 1 ? 'is' : 'are'} kept as part of the drawn segment.`
      : undefined,
  };
};

const makeTurnOff = (base: Partial<RoutePoint> & LatLng): RoutePoint => ({
  id: crypto.randomUUID(),
  name: 'Unknown leg',
  type: 'ul',
  featureType: 'route_waypoint',
  width: POINT_WIDTH,
  isTiming: true,
  isPassing: true,
  segmentType: 'straight',
  ...base,
});

// The segment (as the route is after taking back the connection of a connected one) that [predicate] finds, ready to be
// cut. Takes the connection back first when the segment is connected: the organiser is choosing the point again.
const prepare = (
  routePoints: RoutePoint[],
  standalonePoints: RoutePoint[],
  segmentIndex: number,
): { routePoints: RoutePoint[]; standalonePoints: RoutePoint[]; note?: string } | { notice: string } => {
  const segment = segmentsOf(routePoints, standalonePoints)[segmentIndex];
  if (!segment) return { notice: NOT_ON_A_SEGMENT_NOTICE };
  if (!segment.connected) return { routePoints, standalonePoints };
  const undone = disconnectSegment(routePoints, standalonePoints, (segment.turnOff as RoutePoint).id);
  if (undone.kind === 'notice') return { notice: undone.message };
  return { routePoints: undone.routePoints, standalonePoints: undone.standalonePoints, note: undone.note };
};

const join = (first: string | undefined, second: string | undefined): string | undefined => (
  first && second ? `${first} ${second}` : first ?? second
);

/**
 * The route after the pilot is made to leave a segment at the waypoint [pointId]: the waypoint becomes the unknown-leg
 * point and the rest of the segment its extension. The first waypoint of a segment cannot be it, nor can a waypoint of the
 * last segment, which the pilot does not leave. The end of a segment can: the point then has no extension.
 */
export const connectAtWaypoint = (routePoints: RoutePoint[], standalonePoints: RoutePoint[], pointId: string): SegmentChange => {
  const classified = classifyRoute(routePoints, standalonePoints);
  // A waypoint past the unknown-leg point of a connected segment: the organiser chooses the place again, there
  const past = classified.segments.find((item) => item.connected && item.extension.some((point) => point.id === pointId));
  if (past) {
    const prepared = prepare(routePoints, standalonePoints, past.index);
    if ('notice' in prepared) return { kind: 'notice', message: prepared.notice };
    const result = connectAtWaypoint(prepared.routePoints, prepared.standalonePoints, pointId);
    return result.kind === 'changed' ? { ...result, note: join(prepared.note, result.note) } : result;
  }
  const index = routePoints.findIndex((point) => point.id === pointId);
  if (index === -1) return { kind: 'notice', message: NOT_ON_A_SEGMENT_NOTICE };
  const segment = classified.segments[classified.segmentOf[index]];
  if (classified.legInto[index] === 'unknown' || !segment.points.some((point) => point.id === pointId)) {
    return { kind: 'notice', message: NOT_ON_A_SEGMENT_NOTICE };
  }
  if (segment.index === classified.segments.length - 1) return { kind: 'notice', message: LAST_SEGMENT_NOTICE };
  if (segment.points[0].id === pointId) return { kind: 'notice', message: SEGMENT_START_NOTICE };
  if (segment.turnOff?.id === pointId) return { kind: 'notice', message: ALREADY_THE_POINT_NOTICE };

  const prepared = prepare(routePoints, standalonePoints, segment.index);
  if ('notice' in prepared) return { kind: 'notice', message: prepared.notice };
  const rebuilt = segmentsOf(prepared.routePoints, prepared.standalonePoints)[segment.index];
  const at = rebuilt.points.findIndex((point) => point.id === pointId);
  const turnOff: RoutePoint = {
    ...rebuilt.points[at], type: 'ul', featureType: 'route_waypoint', isTiming: true, isPassing: true, startsNewSegment: undefined,
  };
  const result = connectSegmentAt(
    prepared.routePoints, prepared.standalonePoints, rebuilt, [...rebuilt.points.slice(0, at), turnOff], turnOff, rebuilt.points.slice(at + 1),
  );
  return result.kind === 'changed' ? { ...result, note: join(prepared.note, result.note) } : result;
};

interface DrawnLeg {
  segmentIndex: number;
  from: RoutePoint;
  to: RoutePoint;
  distance: number;
}

const nearestDrawnLeg = (segments: Segment[], click: LatLng): DrawnLeg | null => {
  let best: DrawnLeg | null = null;
  segments.forEach((segment) => {
    const drawn = [...segment.points, ...segment.extension];
    for (let index = 0; index < drawn.length - 1; index += 1) {
      const distance = legDistance(drawn[index], drawn[index + 1], click);
      if (!best || distance < best.distance) best = { segmentIndex: segment.index, from: drawn[index], to: drawn[index + 1], distance };
    }
  });
  return best;
};

/**
 * The route after the pilot is made to leave a segment at the place on it that was clicked: a point exactly on the leg
 * (on a straight leg), or on the curve, which is cut there with its shape kept (a curved leg). The rest of the segment
 * after the point is its extension. A click on a segment that is already connected chooses the place again.
 */
export const connectAtLeg = (routePoints: RoutePoint[], standalonePoints: RoutePoint[], click: LatLng): SegmentChange => {
  const segments = segmentsOf(routePoints, standalonePoints);
  const hit = nearestDrawnLeg(segments, click);
  if (!hit) return { kind: 'notice', message: NOT_ON_A_SEGMENT_NOTICE };
  if (hit.segmentIndex === segments.length - 1) return { kind: 'notice', message: LAST_SEGMENT_NOTICE };

  let place: { location: LatLng; segmentType: 'straight' | 'curved'; firstControl?: LatLng; secondControl?: LatLng };
  const curved = hit.to.segmentType === 'curved' && hasControl(hit.to);
  if (curved) {
    const control = { lat: hit.to.controlLat as number, lng: hit.to.controlLng as number };
    const t = nearestCurveParameter(hit.from, control, hit.to, click);
    if (t < MIN_END_FRACTION || t > 1 - MIN_END_FRACTION) return { kind: 'notice', message: TOO_CLOSE_TO_POINT_NOTICE };
    const split = splitCurve(hit.from, control, hit.to, t);
    place = { location: split.middle, segmentType: 'curved', firstControl: split.firstControl, secondControl: split.secondControl };
  } else {
    const fraction = straightFraction(hit.from, hit.to, click);
    if (fraction < MIN_END_FRACTION || fraction > 1 - MIN_END_FRACTION) return { kind: 'notice', message: TOO_CLOSE_TO_POINT_NOTICE };
    place = { location: getIntermediatePoint(hit.from, hit.to, fraction), segmentType: 'straight' };
  }

  const prepared = prepare(routePoints, standalonePoints, hit.segmentIndex);
  if ('notice' in prepared) return { kind: 'notice', message: prepared.notice };
  const rebuilt = segmentsOf(prepared.routePoints, prepared.standalonePoints)[hit.segmentIndex];
  const at = rebuilt.points.findIndex((point) => point.id === hit.from.id);
  const after = rebuilt.points[at + 1];
  const turnOff = makeTurnOff({
    lat: place.location.lat,
    lng: place.location.lng,
    segmentType: place.segmentType,
    controlLat: place.firstControl?.lat,
    controlLng: place.firstControl?.lng,
  });
  const tail: RoutePoint[] = [
    place.secondControl
      ? { ...after, segmentType: 'curved', controlLat: place.secondControl.lat, controlLng: place.secondControl.lng }
      : { ...after, segmentType: 'straight', controlLat: undefined, controlLng: undefined },
    ...rebuilt.points.slice(at + 2),
  ];
  const result = connectSegmentAt(
    prepared.routePoints, prepared.standalonePoints, rebuilt, [...rebuilt.points.slice(0, at + 1), turnOff], turnOff, tail,
  );
  return result.kind === 'changed' ? { ...result, note: join(prepared.note, result.note) } : result;
};

// ---- Further unknown-leg points -------------------------------------------------------------------------------------

/**
 * The route with a further unknown-leg point on the unknown leg that was clicked. It is placed exactly on the leg, where
 * the click is; nothing is drawn there for the contestants. The connection then has two straight legs, each with its own
 * photo and course. Hidden gates on the leg stay on the part of it they are on.
 */
export const addChainedPoint = (routePoints: RoutePoint[], standalonePoints: RoutePoint[], click: LatLng): SegmentChange => {
  const classified = classifyRoute(routePoints, standalonePoints);
  let best: { index: number; distance: number } | null = null;
  // The unknown legs are the legs into the points of a connection and into the first point of the next segment
  routePoints.forEach((point, index) => {
    if (classified.legInto[index] !== 'unknown') return;
    const distance = getDistanceFromLine(click, routePoints[index - 1], point);
    if (!best || distance < best.distance) best = { index, distance };
  });
  const hit = best as { index: number; distance: number } | null;
  if (!hit) return { kind: 'notice', message: NOT_ON_AN_UNKNOWN_LEG_NOTICE };
  const from = routePoints[hit.index - 1];
  const to = routePoints[hit.index];
  const fraction = straightFraction(from, to, click);
  if (fraction < MIN_END_FRACTION || fraction > 1 - MIN_END_FRACTION) return { kind: 'notice', message: TOO_CLOSE_TO_POINT_NOTICE };
  const location = getIntermediatePoint(from, to, fraction);
  const point = makeTurnOff({ lat: location.lat, lng: location.lng });
  const nextRoutePoints = [...routePoints];
  nextRoutePoints.splice(hit.index, 0, point);
  return { kind: 'changed', routePoints: nextRoutePoints, standalonePoints, turnOffId: point.id };
};

// ---- Keeping the point on its segment --------------------------------------------------------------------------------

// An unknown-leg point P lies on its segment: on the leg from the waypoint before it to its first extension waypoint,
// which the contestants see drawn straight on (or as one smooth curve) through P. When that waypoint, the extension
// waypoint or P itself is moved, P stays ON the segment, so that the segment does not bend there (which would show where
// the point is):
//  - when the waypoint before P or the first extension waypoint (or a curve handle) moved, P keeps its place along the
//    leg in proportion (the same fraction of the straight leg, the same parameter of the curve) and moves with it;
//  - when P itself was dragged, it slides: it goes to the nearest place on the leg.
// Hidden gates on the unknown legs from P lose their leg when P moves, and are removed.

const POSITION_TOLERANCE_METRES = 0.5;
const GATE_MOVE_METRES = 1;

const samePlace = (a: LatLng, b: LatLng): boolean => getDistance(a, b) <= POSITION_TOLERANCE_METRES;

const sameControl = (a: RoutePoint, b: RoutePoint): boolean => {
  const aCurved = a.segmentType === 'curved' && hasControl(a);
  const bCurved = b.segmentType === 'curved' && hasControl(b);
  if (!aCurved && !bCurved) return true;
  if (aCurved !== bCurved) return false;
  return samePlace({ lat: a.controlLat as number, lng: a.controlLng as number }, { lat: b.controlLat as number, lng: b.controlLng as number });
};

interface Anchor {
  turnOff: RoutePoint;
  before: RoutePoint;
  extension: RoutePoint;
  connection: RoutePoint[];
}

const anchorsOf = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): Map<string, Anchor> => {
  const anchors = new Map<string, Anchor>();
  segmentsOf(routePoints, standalonePoints).forEach((segment) => {
    if (!segment.turnOff || segment.extension.length === 0) return;
    const before = [...segment.points.slice(0, -1)].reverse().find((point) => point.type !== 'secret');
    if (!before) return;
    anchors.set(segment.turnOff.id, {
      turnOff: segment.turnOff, before, extension: segment.extension[0], connection: segment.connection,
    });
  });
  return anchors;
};

export interface Settled {
  routePoints: RoutePoint[];
  standalonePoints: RoutePoint[];
  // Hidden gates removed because the unknown leg they were on moved with its point.
  removedGates: RoutePoint[];
}

/**
 * [after] with every unknown-leg point back on its segment, given the route as it was ([before], itself in order), and
 * the stale marks of a half-built route removed. The same arrays come back when nothing needs changing.
 */
export const settleRoute = (
  before: { routePoints: RoutePoint[]; standalonePoints: RoutePoint[] } | null,
  after: { routePoints: RoutePoint[]; standalonePoints: RoutePoint[] },
): Settled => {
  let { routePoints, standalonePoints } = after;
  const removedGates: RoutePoint[] = [];

  // A mark that no longer means anything: on the first point, or on a point that already follows an unknown-leg point
  const classified = classifyRoute(routePoints, standalonePoints);
  const stale = routePoints.filter((point, index) => point.startsNewSegment && (index === 0 || classified.legInto[index] === 'unknown'));
  if (stale.length > 0) {
    const ids = new Set(stale.map((point) => point.id));
    routePoints = routePoints.map((point) => (ids.has(point.id) ? { ...point, startsNewSegment: undefined } : point));
  }

  if (before) {
    const oldAnchors = anchorsOf(before.routePoints, before.standalonePoints);
    const newAnchors = anchorsOf(routePoints, standalonePoints);
    const patches = new Map<string, Partial<RoutePoint>>();
    const goneGates = new Set<string>();
    newAnchors.forEach((now, id) => {
      const old = oldAnchors.get(id);
      if (!old || old.before.id !== now.before.id || old.extension.id !== now.extension.id) return;
      const moved = {
        before: !samePlace(old.before, now.before) || !sameControl(old.before, now.before),
        point: !samePlace(old.turnOff, now.turnOff) || !sameControl(old.turnOff, now.turnOff),
        extension: !samePlace(old.extension, now.extension) || !sameControl(old.extension, now.extension),
      };
      if (!moved.before && !moved.point && !moved.extension) return;
      const curved = now.turnOff.segmentType === 'curved' && now.extension.segmentType === 'curved'
        && hasControl(now.turnOff) && hasControl(now.extension);
      const straight = now.turnOff.segmentType !== 'curved' && now.extension.segmentType !== 'curved';
      if (!curved && !straight) return;
      // Only P itself was dragged (it moved, and so did the handles of the curves into and out of it, which a drag carries
      // along; nothing else did): it slides along the segment
      const draggedAlone = !samePlace(old.turnOff, now.turnOff) && !moved.before && samePlace(old.extension, now.extension);

      let location: LatLng;
      let turnOffControl: LatLng | undefined;
      let extensionControl: LatLng | undefined;
      if (straight) {
        const fraction = draggedAlone
          ? Math.max(MIN_END_FRACTION, Math.min(1 - MIN_END_FRACTION, straightFraction(now.before, now.extension, now.turnOff)))
          : proportion(old);
        if (fraction === null) return;
        location = getIntermediatePoint(now.before, now.extension, fraction);
      } else {
        const oldCurve = joinCurveRun(old.before, [
          { control: { lat: old.turnOff.controlLat as number, lng: old.turnOff.controlLng as number }, end: old.turnOff },
          { control: { lat: old.extension.controlLat as number, lng: old.extension.controlLng as number }, end: old.extension },
        ]).control;
        const t = nearestCurveParameter(old.before, oldCurve, old.extension, draggedAlone ? now.turnOff : old.turnOff);
        const curve = draggedAlone
          ? oldCurve
          : joinCurveRun(now.before, [
            { control: { lat: now.turnOff.controlLat as number, lng: now.turnOff.controlLng as number }, end: old.turnOff },
            { control: { lat: now.extension.controlLat as number, lng: now.extension.controlLng as number }, end: now.extension },
          ]).control;
        const parameter = Math.max(MIN_END_FRACTION, Math.min(1 - MIN_END_FRACTION, t));
        const split = splitCurve(now.before, curve, now.extension, parameter);
        location = split.middle;
        turnOffControl = split.firstControl;
        extensionControl = split.secondControl;
      }
      const controlsKept = !turnOffControl || !extensionControl || (
        samePlace(turnOffControl, { lat: now.turnOff.controlLat as number, lng: now.turnOff.controlLng as number })
        && samePlace(extensionControl, { lat: now.extension.controlLat as number, lng: now.extension.controlLng as number })
      );
      // Only the first unknown leg (from P to the first chained point, or to the next segment) changed with P: hidden gates
      // on later legs of a chain keep both their end points
      if (getDistance(old.turnOff, location) > GATE_MOVE_METRES) {
        const firstChained = now.connection.findIndex((point) => point.type === 'ul');
        (firstChained < 0 ? now.connection : now.connection.slice(0, firstChained))
          .filter((point) => point.type === 'secret').forEach((gate) => goneGates.add(gate.id));
      }
      if (samePlace(location, now.turnOff) && controlsKept) return;
      patches.set(now.turnOff.id, {
        lat: location.lat, lng: location.lng,
        ...(turnOffControl ? { controlLat: turnOffControl.lat, controlLng: turnOffControl.lng } : {}),
      });
      if (extensionControl) patches.set(now.extension.id, { controlLat: extensionControl.lat, controlLng: extensionControl.lng });
    });
    if (patches.size > 0) {
      routePoints = routePoints.map((point) => (patches.has(point.id) ? { ...point, ...patches.get(point.id) } : point));
      standalonePoints = standalonePoints.map((point) => (patches.has(point.id) ? { ...point, ...patches.get(point.id) } : point));
    }
    if (goneGates.size > 0) {
      removedGates.push(...routePoints.filter((point) => goneGates.has(point.id)));
      routePoints = routePoints.filter((point) => !goneGates.has(point.id));
    }
  }
  return { routePoints, standalonePoints, removedGates };
};

// How far along the straight leg from the waypoint before to the first extension waypoint the point was: null for a leg
// of no length.
function proportion(anchor: Anchor): number | null {
  const toPoint = getDistance(anchor.before, anchor.turnOff);
  const rest = getDistance(anchor.turnOff, anchor.extension);
  return toPoint + rest > 0 ? toPoint / (toPoint + rest) : null;
}
