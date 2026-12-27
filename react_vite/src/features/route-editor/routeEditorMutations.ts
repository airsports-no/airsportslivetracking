import { Gate, ObservationMarker, Polygon, RoutePoint } from '../../types';

export function updateItemById<T extends { id: string }>(
  items: T[],
  selectedId: string | null,
  updater: (item: T) => T,
): T[] {
  return items.map((item) => (item.id === selectedId ? updater(item) : item));
}

export function reorderItemsById<T extends { id: string }>(
  items: T[],
  selectedId: string | null,
  direction: 'up' | 'down',
): T[] {
  const index = items.findIndex((item) => item.id === selectedId);
  if (index === -1) return items;

  const reordered = [...items];
  if (direction === 'up' && index > 0) {
    [reordered[index], reordered[index - 1]] = [reordered[index - 1], reordered[index]];
  } else if (direction === 'down' && index < reordered.length - 1) {
    [reordered[index], reordered[index + 1]] = [reordered[index + 1], reordered[index]];
  }
  return reordered;
}

export function deleteItemById<T extends { id: string }>(items: T[], selectedId: string | null): T[] {
  return items.filter((item) => item.id !== selectedId);
}

/**
 * The checks a new secret (hidden) gate starts with: the gate check is on, and the time check too unless the hidden gates
 * are not time gates of the task (the task type's hidden_gates_untimed: 2.A1, 2.A3, 2.A4, 2.A5). The organiser can still
 * change either in the point editor.
 */
export const secretGateChecks = (hiddenGatesTimed = true): Pick<RoutePoint, 'isTiming' | 'isPassing'> => (
  { isTiming: hiddenGatesTimed, isPassing: true }
);

/** The hidden gates of the route that have a time check: where hidden gates are not timed, worth a word in the guide. */
export const timedHiddenGates = (points: RoutePoint[]): RoutePoint[] => (
  points.filter((point) => point.type === 'secret' && point.isTiming)
);

/** What the guide says about the timed hidden gates of a task whose hidden gates are not timed (none where there is no note). */
export const timedHiddenGateWarnings = (points: RoutePoint[], note: string | null | undefined): string[] => {
  const timed = timedHiddenGates(points);
  if (!note || timed.length === 0) return [];
  const names = timed.map((point) => `"${point.name}"`).join(', ');
  return [`Timing Check is on for the hidden ${timed.length === 1 ? 'gate' : 'gates'} ${names}. ${note}`];
};

const METRES_PER_NAUTICAL_MILE = 1852;

/** A gate's width is kept in metres and shown in nautical miles. */
export const nauticalMilesToMetres = (nauticalMiles: number): number => Math.round(nauticalMiles * METRES_PER_NAUTICAL_MILE);
export const metresToNauticalMiles = (metres: number): number => metres / METRES_PER_NAUTICAL_MILE;

/** The points with the given ids given the width (in metres); the others are as they were. */
export function setWidthOfPoints(points: RoutePoint[], ids: ReadonlySet<string>, widthMetres: number): RoutePoint[] {
  return points.map((point) => (ids.has(point.id) ? { ...point, width: widthMetres } : point));
}

export function normalizeDeletedBackboneRoutePoints(points: RoutePoint[]): RoutePoint[] {
  if (points.length === 0) return points;
  const normalized = [...points];
  normalized[0] = { ...normalized[0], type: 'sp', featureType: 'route_waypoint', name: 'SP' };
  normalized[normalized.length - 1] = {
    ...normalized[normalized.length - 1],
    type: 'fp',
    featureType: 'route_waypoint',
    name: 'FP',
  };
  return normalized;
}

export function renumberRoutePoints(points: RoutePoint[], isThreePointBackboneTask: boolean): RoutePoint[] {
  let waypointCounter = 0;
  let secretCounter = 1;

  return points.map((point, index) => {
    const nextPoint = { ...point };
    if (index === 0) {
      nextPoint.type = 'sp';
      nextPoint.name = 'SP';
      waypointCounter = 0;
      secretCounter = 1;
    } else if (index === points.length - 1) {
      nextPoint.type = 'fp';
      nextPoint.name = 'FP';
    } else if (isThreePointBackboneTask && index === 1) {
      // Three-point backbone tasks keep the middle backbone point fixed as MP
      // even after reverse/reorder actions.
      nextPoint.type = 'tp';
      nextPoint.name = 'MP';
    } else if (point.type === 'secret') {
      nextPoint.name = `Secret ${waypointCounter}.${secretCounter++}`;
    } else {
      waypointCounter += 1;
      nextPoint.name = `WP ${waypointCounter}`;
      // An unknown-leg trigger stays one: only its name follows the numbering
      if ((nextPoint.featureType === 'route_waypoint' || !nextPoint.featureType) && nextPoint.type !== 'ul') {
        nextPoint.type = 'tp';
      }
      secretCounter = 1;
    }
    return nextPoint;
  });
}

export const CANNOT_REVERSE_CONNECTED_NOTICE = 'A route with unknown legs cannot be reversed: where the pilot leaves each segment, and the part of the segment beyond that, only make sense in the direction they were drawn. Disconnect the segments first, or draw the route the other way round.';

// Whether the route holds unknown-leg points (a 2.A5 route whose segments are connected). Its connections have a
// direction (the pilot leaves a segment at the point, and the drawn segment goes on past it), so it has no reversal.
export const hasConnectedSegments = (points: RoutePoint[]): boolean => points.some((point) => point.type === 'ul');

export function reverseRoutePoints(points: RoutePoint[], isThreePointBackboneTask: boolean): RoutePoint[] {
  if (points.length < 2 || hasConnectedSegments(points)) {
    return points;
  }

  // A mark "this waypoint starts a new segment" sits on the first point of the segment: after the reversal that is the
  // point that preceded the marked one, which is now the first of the segment (the break stays between the same two)
  const markedAfter = new Set(points.flatMap((point, index) => (index > 0 && point.startsNewSegment ? [points[index - 1].id] : [])));
  const reversedPoints = [...points].reverse().map((point) => {
    const { startsNewSegment: _mark, ...rest } = point;
    return (markedAfter.has(point.id) ? { ...rest, startsNewSegment: true } : rest) as RoutePoint;
  });
  const segmentInfo = points.slice(1).map((point) => ({
    segmentType: point.segmentType,
    controlLat: point.controlLat,
    controlLng: point.controlLng,
  }));
  const reversedSegmentInfo = segmentInfo.reverse();

  const updated = reversedPoints.map((point, index) => {
    const nextPoint = { ...point };

    if (index === 0) {
      nextPoint.type = 'sp';
      nextPoint.name = 'SP';
    } else if (index === reversedPoints.length - 1) {
      nextPoint.type = 'fp';
      nextPoint.name = 'FP';
    } else if (isThreePointBackboneTask && index === 1) {
      nextPoint.type = 'tp';
      nextPoint.name = 'MP';
    } else if (nextPoint.type !== 'secret' && nextPoint.type !== 'ul') {
      nextPoint.type = 'tp';
    }

    if (index > 0 && !nextPoint.startsNewSegment) {
      const segment = reversedSegmentInfo[index - 1];
      nextPoint.segmentType = segment.segmentType || 'straight';
      nextPoint.controlLat = segment.controlLat;
      nextPoint.controlLng = segment.controlLng;
    } else {
      nextPoint.segmentType = 'straight';
      delete nextPoint.controlLat;
      delete nextPoint.controlLng;
    }

    return nextPoint;
  });

  return renumberRoutePoints(updated, isThreePointBackboneTask);
}

export type SelectionCollectionMap = {
  routePoints: RoutePoint[];
  standalonePoints: RoutePoint[];
  gates: Gate[];
  observationMarkers: ObservationMarker[];
  polygons: Polygon[];
};

// The route point [id] turned into a point of [nextType] (the guide's conversion of a selected point). Whether this
// changes the route's legs (a hidden gate turned into an unknown-leg point ends legs) is for planRouteChange to decide.
export function convertPointType(
  points: RoutePoint[],
  id: string,
  nextType: RoutePoint['type'],
  nextFeatureType: RoutePoint['featureType'] | undefined,
): RoutePoint[] {
  return updateItemById(points, id, (point) => ({
    ...point,
    type: nextType,
    featureType: nextFeatureType || point.featureType || 'route_waypoint',
  }));
}
