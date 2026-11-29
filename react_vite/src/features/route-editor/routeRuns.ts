import type { RoutePoint } from '../../types';
import { classifyRoute } from './unknownLegSegments';

// How the route editor draws the route: which legs are drawn as part of a segment (the contestants see them), which are
// the extension of a segment past its unknown-leg point (the contestants see them too, so they are drawn like the
// segment), and which are unknown legs (the pilot flies them off any drawn segment: drawn dashed). A leg is drawn from
// [from] to [to]; the curve of a curved leg is the one stored on [to].

export interface DrawnLeg {
  from: RoutePoint;
  to: RoutePoint;
}

export interface RouteRuns {
  segments: DrawnLeg[][];
  extensions: DrawnLeg[][];
  unknownLegs: DrawnLeg[][];
}

// Consecutive legs of one kind are a run; a leg of another kind, or none, ends it.
export const routeRuns = (routePoints: RoutePoint[], standalonePoints: RoutePoint[]): RouteRuns => {
  const { segments: described, legInto } = classifyRoute(routePoints, standalonePoints);
  const runs: RouteRuns = { segments: [], extensions: [], unknownLegs: [] };
  let currentKind: 'segment' | 'unknown' | null = null;
  routePoints.forEach((point, index) => {
    const kind = legInto[index];
    if (index === 0 || kind === 'none') {
      currentKind = null;
      return;
    }
    const leg = { from: routePoints[index - 1], to: point };
    const bucket = kind === 'unknown' ? runs.unknownLegs : runs.segments;
    if (currentKind !== kind) bucket.push([]);
    bucket[bucket.length - 1].push(leg);
    currentKind = kind;
  });
  described.forEach((segment) => {
    if (!segment.turnOff || segment.extension.length === 0) return;
    const chain = [segment.turnOff, ...segment.extension];
    runs.extensions.push(chain.slice(1).map((to, index) => ({ from: chain[index], to })));
  });
  return runs;
};
