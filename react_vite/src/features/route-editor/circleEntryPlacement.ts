import type { RoutePoint } from '../../types';

// 2.A7 Circle: where the entry marker X should go. The X gate is crossed on the straight run in over SP and CM, and that
// crossing is judged as the straight entry (display/calculators/circle_calculator.py _is_valid_straight_entry): the line
// from where the pilot crossed SP to where it crossed X must pass within 75 m of CM and run within 20 degrees of the
// SP-CM bearing. The scorer uses the crossings, anywhere along the gates, not the markers: an X marker before CM
// (between SP and CM) or beside the SP-CM line makes such a straight entry hard or impossible to fly, and a pilot who
// does not fly it is disqualified ("circle entry not flown over SP and CM"). The editor warns of it; it does not refuse
// the route.

/** ENTRY_CENTRE_DISTANCE_M in circle_calculator.py. */
export const CIRCLE_ENTRY_CENTRE_DISTANCE_M = 75;
/** ENTRY_BEARING_TOLERANCE_DEG in circle_calculator.py. */
export const CIRCLE_ENTRY_BEARING_TOLERANCE_DEG = 20;

const EARTH_RADIUS_M = 6371000;

/** East and north in metres of `point` from `origin` (flat: the markers are a few kilometres apart). */
function local(origin: { lat: number; lng: number }, point: { lat: number; lng: number }): [number, number] {
  const radians = Math.PI / 180;
  return [
    (point.lng - origin.lng) * radians * EARTH_RADIUS_M * Math.cos(origin.lat * radians),
    (point.lat - origin.lat) * radians * EARTH_RADIUS_M,
  ];
}

export interface CircleEntryPlacement {
  /** How far CM is from the line SP-X (its closest point between SP and X), in metres. */
  centreDistanceM: number;
  /** The angle between the bearings SP-X and SP-CM, in degrees. */
  bearingDifferenceDeg: number;
  valid: boolean;
}

/** How X lies against SP and CM, judged like the scorer judges the run in; null without all three markers. */
export function circleEntryPlacement(points: readonly RoutePoint[]): CircleEntryPlacement | null {
  const find = (featureType: RoutePoint['featureType']) => points.find((p) => p.featureType === featureType);
  const start = find('circle_start_marker');
  const centre = find('circle_center_marker');
  const entry = find('circle_entry_marker');
  if (!start || !centre || !entry) return null;
  const [ex, ey] = local(start, entry);
  const [cx, cy] = local(start, centre);
  const length2 = ex * ex + ey * ey;
  const along = length2 > 0 ? Math.min(1, Math.max(0, (cx * ex + cy * ey) / length2)) : 0;
  const centreDistanceM = Math.hypot(cx - along * ex, cy - along * ey);
  const bearing = (x: number, y: number) => (Math.atan2(x, y) * 180) / Math.PI;
  const difference = Math.abs(bearing(ex, ey) - bearing(cx, cy)) % 360;
  const bearingDifferenceDeg = difference > 180 ? 360 - difference : difference;
  return {
    centreDistanceM,
    bearingDifferenceDeg,
    valid: centreDistanceM <= CIRCLE_ENTRY_CENTRE_DISTANCE_M && bearingDifferenceDeg <= CIRCLE_ENTRY_BEARING_TOLERANCE_DEG,
  };
}

export const CIRCLE_ENTRY_PLACEMENT_HELP =
  'Put X on the line from SP through CM, a little past CM (inside the smallest radius flown): pilots cross X on the '
  + 'straight run over SP and CM, and the line from their SP crossing to their X crossing must pass within 75 m of CM.';

/**
 * The warning for an X marker that makes the straight entry hard to fly, or none. `points` are every point of the route:
 * a circle marker loaded without its point type is among the route points, not the standalone ones.
 */
export function circleEntryWarnings(points: readonly RoutePoint[]): string[] {
  const placement = circleEntryPlacement(points);
  if (!placement || placement.valid) return [];
  return [
    `The circle entry X is not beyond CM on the line from SP through CM (CM is ${Math.round(placement.centreDistanceM)} m `
    + 'from the line SP to X): pilots may not be able to fly a straight entry through CM, and a pilot who does not is '
    + 'disqualified ("circle entry not flown over SP and CM"). '
    + CIRCLE_ENTRY_PLACEMENT_HELP,
  ];
}
