import type { LatLng, RoutePoint } from '../../types';
import { hasControl } from './curveControl';
import { MIN_CURVE_END_FRACTION, nearestCurveParameter, splitCurve, TOO_CLOSE_TO_LEG_END_NOTICE } from './curveSplit';
import { nearestSegmentIndex } from './routeEditorMapClickHelpers';
import { buildDummyBranchWaypoint } from './unknownLegWizard';

// An unknown-leg point on a curve (2.A5). The line the contestants see should pass through the point without a bend, and
// the smoothest way to do that is to put the point on a curve: the organiser draws one curved leg from the previous waypoint
// to the waypoint where the line is to end, and clicks the curve where the unknown-leg point is to be. The curve is cut in
// two there, exactly (see splitCurve): the first part becomes the true leg that ends at the new unknown-leg point and the
// second part the curved leg from it to its first extension waypoint, which is the waypoint the curve ended at. The two
// curves are one curve, so the line has the same direction on both sides of the point. The true route then goes on from the
// point to the waypoint after the one the curve ended at, which is the organiser's real next leg.

export const NOT_A_CURVED_LEG_NOTICE = 'That leg is straight. Click a curved leg to put the point on its curve, or click a route waypoint to make it the unknown-leg point.';
export const CURVE_END_NOT_A_TURN_POINT_NOTICE = 'The curve must end at an ordinary turn point: that point becomes the first extension waypoint.';
export const CURVE_STARTS_AT_UNKNOWN_LEG_NOTICE = 'The contestants do not see the leg after an unknown-leg point. Click a curved leg that they fly.';

export type UnknownLegOnCurve =
  // The click cannot place the point where it is: the editor says why
  | { kind: 'notice'; message: string }
  | { kind: 'placed'; routePoints: RoutePoint[]; standalonePoints: RoutePoint[]; triggerId: string };

/**
 * The route after a click on a curved leg while an unknown-leg point is being chosen. The curved leg nearest to [click]
 * is cut at the click: the new unknown-leg point takes the place of the waypoint the curve ended at (the second half of the
 * curve is its extension leg, to a first extension waypoint where that waypoint was), and the shape of the line is unchanged.
 * A leg that cannot be used says why instead.
 */
export function placeUnknownLegOnCurve(routePoints: RoutePoint[], standalonePoints: RoutePoint[], click: LatLng): UnknownLegOnCurve {
  const index = nearestSegmentIndex(routePoints, click);
  if (index === -1) return { kind: 'notice', message: NOT_A_CURVED_LEG_NOTICE };
  const start = routePoints[index];
  const end = routePoints[index + 1];
  if (end.segmentType !== 'curved' || !hasControl(end)) return { kind: 'notice', message: NOT_A_CURVED_LEG_NOTICE };
  if (start.type === 'ul') return { kind: 'notice', message: CURVE_STARTS_AT_UNKNOWN_LEG_NOTICE };
  if (end.type !== 'tp') return { kind: 'notice', message: CURVE_END_NOT_A_TURN_POINT_NOTICE };

  const control = { lat: end.controlLat, lng: end.controlLng };
  const t = nearestCurveParameter(start, control, end, click);
  if (t < MIN_CURVE_END_FRACTION || t > 1 - MIN_CURVE_END_FRACTION) {
    return { kind: 'notice', message: TOO_CLOSE_TO_LEG_END_NOTICE };
  }
  const { firstControl, middle, secondControl } = splitCurve(start, control, end, t);

  const trigger: RoutePoint = {
    ...end,
    id: crypto.randomUUID(),
    name: 'Unknown leg',
    type: 'ul',
    featureType: 'route_waypoint',
    lat: middle.lat,
    lng: middle.lng,
    segmentType: 'curved',
    controlLat: firstControl.lat,
    controlLng: firstControl.lng,
  };
  const extension: RoutePoint = {
    ...buildDummyBranchWaypoint({ lat: end.lat, lng: end.lng }, trigger, []),
    segmentType: 'curved',
    controlLat: secondControl.lat,
    controlLng: secondControl.lng,
  };

  const nextRoutePoints = [...routePoints.slice(0, index + 1), trigger];
  routePoints.slice(index + 2).forEach((point, offset) => {
    // The leg that left the waypoint the curve ended at now leaves the unknown-leg point: its curve (made for another start
    // point) is not kept, and the contestants do not see the leg anyway
    nextRoutePoints.push(offset === 0 && point.segmentType === 'curved'
      ? { ...point, segmentType: 'straight', controlLat: undefined, controlLng: undefined }
      : point);
  });
  return { kind: 'placed', routePoints: nextRoutePoints, standalonePoints: [...standalonePoints, extension], triggerId: trigger.id };
}
