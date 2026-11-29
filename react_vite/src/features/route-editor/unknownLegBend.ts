import shared from './unknownLegBend.json';
import type { LatLng, RoutePoint } from '../../types';
import { getAngleDiff, getBearing } from '../../utils/geoUtils';
import { hasControl } from './curveControl';
import { UNKNOWN_LEG_TRIGGER_TYPE } from './unknownLegWizard';

// 2.A5: the segment the contestants see does not stop at an unknown-leg point, it goes on along the point's extension
// waypoints. A bend in that segment at the point shows where the point is. The bend is the change of direction between the
// segment arriving at the point and the segment leaving it towards the first extension waypoint, each as it is drawn: for a
// curved leg the direction of the curve at the point (its tangent), not of its chord. A bend is warned about, never
// prevented. The same measure is in display/services/unknown_leg_bend.py.

// Below this many degrees the line counts as passing straight through the point: a point clicked by hand is never exactly
// on the line. The value, and why, is in display/services/unknown_leg_bend.py; the file is shared with it.
export const UNKNOWN_LEG_BEND_TOLERANCE_DEGREES: number = shared.toleranceDegrees;

const sameLocation = (a: LatLng, b: LatLng): boolean => a.lat === b.lat && a.lng === b.lng;

// The direction the line travels where the leg that ends at [point] arrives, from [previous]: the curve's end tangent when
// the leg is curved, otherwise the final bearing of the straight leg (the great circle through both).
export const inboundBearing = (previous: LatLng, point: RoutePoint): number => {
  if (point.segmentType === 'curved' && hasControl(point)) {
    const control = { lat: point.controlLat, lng: point.controlLng };
    if (!sameLocation(control, point)) return getBearing(control, point);
  }
  return (getBearing(point, previous) + 180) % 360;
};

// The direction the line travels where the leg to [extension] leaves [from]: the curve's start tangent when the leg is
// curved, otherwise the initial bearing of the straight leg.
export const outboundBearing = (from: LatLng, extension: RoutePoint): number => {
  if (extension.segmentType === 'curved' && hasControl(extension)) {
    const control = { lat: extension.controlLat, lng: extension.controlLng };
    if (!sameLocation(control, from)) return getBearing(from, control);
  }
  return getBearing(from, extension);
};

// The extension waypoints of an unknown-leg point, in the order of the line.
export const extensionsOf = (triggerId: string, standalonePoints: RoutePoint[]): RoutePoint[] => (
  standalonePoints
    .filter((point) => point.featureType === 'dummy_branch_waypoint' && point.triggerPointId === triggerId)
    .sort((left, right) => (left.branchSequence ?? 0) - (right.branchSequence ?? 0))
);

// The unknown-leg point at [index] of the route and the leg that arrives at it: null for the first point.
const previousOf = (routePoints: RoutePoint[], index: number): RoutePoint | null => (index > 0 ? routePoints[index - 1] : null);

export interface UnknownLegBend {
  triggerId: string;
  name: string;
  lat: number;
  lng: number;
  // How far the line turns at the point, in degrees: always positive.
  bendDegrees: number;
  direction: 'left' | 'right';
}

// The unknown-leg points where the line the contestants see bends by more than [tolerance] degrees. A point with no
// extension waypoint (the route lacks one), or at the start of the route, has nothing to compare and is not reported.
export const unknownLegBends = (
  routePoints: RoutePoint[],
  standalonePoints: RoutePoint[],
  tolerance: number = UNKNOWN_LEG_BEND_TOLERANCE_DEGREES,
): UnknownLegBend[] => {
  const bends: UnknownLegBend[] = [];
  routePoints.forEach((point, index) => {
    if (point.type !== UNKNOWN_LEG_TRIGGER_TYPE) return;
    const previous = previousOf(routePoints, index);
    const [first] = extensionsOf(point.id, standalonePoints);
    if (!previous || !first) return;
    // Positive: the line turns to the right (bearings grow clockwise)
    const signedTurn = getAngleDiff(outboundBearing(point, first), inboundBearing(previous, point));
    if (Math.abs(signedTurn) > tolerance) {
      bends.push({
        triggerId: point.id,
        name: point.name,
        lat: point.lat,
        lng: point.lng,
        bendDegrees: Math.abs(signedTurn),
        direction: signedTurn > 0 ? 'right' : 'left',
      });
    }
  });
  return bends;
};

// What is wrong, why it matters and how to fix it. The words of the backend's warning (unknown_leg_bend_message).
export const unknownLegBendMessage = (name: string, bendDegrees: number): string => (
  `The segment turns ${bendDegrees.toFixed(0)} degrees at the unknown-leg point "${name}", so contestants can see where it is. `
  + 'Choose a place where the segment runs straight on or curves smoothly.'
);

export const unknownLegBendWarnings = (bends: UnknownLegBend[]): string[] => (
  bends.map((bend) => unknownLegBendMessage(bend.name, bend.bendDegrees))
);
