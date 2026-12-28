import L from 'leaflet';
import type { NavigationTaskCatalogueTarget, RouteData, Waypoint } from '../../types';

const DEFAULT_CIRCLE_RADIUS_M = 750;

function finite(lat: unknown, lng: unknown): lat is number {
  return typeof lat === 'number' && typeof lng === 'number' && Number.isFinite(lat) && Number.isFinite(lng);
}

function extendWithGates(bounds: L.LatLngBounds, gates: Waypoint[] | undefined) {
  for (const gate of gates ?? []) {
    // gate_line is [lat, lng], as the map draws it
    if (Array.isArray(gate.gate_line) && gate.gate_line.length >= 2) {
      for (const [lat, lng] of gate.gate_line) if (finite(lat, lng)) bounds.extend([lat, lng]);
    } else if (finite(gate.latitude, gate.longitude)) {
      bounds.extend([gate.latitude, gate.longitude]);
    }
  }
}

/**
 * What the map should show of a task: the route's waypoints when it has any; otherwise (2.A6, 2.A7, 2.B2, 2.B3 and the
 * other tasks without a route) everything drawn for it - the zones (a landing area among them), the take-off and landing
 * gates, the catalogue targets and the circle task's markers (with the circle's outer radius). Invalid bounds when there
 * is nothing to show; coordinates that are not finite are left out.
 */
export function taskBounds(
  route: Pick<RouteData, 'waypoints' | 'takeoff_gates' | 'landing_gates' | 'prohibited_set'> | null | undefined,
  catalogueTargets: NavigationTaskCatalogueTarget[] = [],
  circleRadiusMaxM?: number,
): L.LatLngBounds {
  const bounds = L.latLngBounds([]);
  if (!route) return bounds;
  const waypoints = (route.waypoints ?? []).filter(w => finite(w.latitude, w.longitude));
  if (waypoints.length > 0) {
    for (const w of waypoints) bounds.extend([w.latitude, w.longitude]);
    return bounds;
  }
  // Zone paths are [lng, lat]
  for (const zone of route.prohibited_set ?? []) {
    for (const [lng, lat] of zone.path ?? []) if (finite(lat, lng)) bounds.extend([lat, lng]);
  }
  extendWithGates(bounds, route.takeoff_gates);
  extendWithGates(bounds, route.landing_gates);
  const radius = Number.isFinite(Number(circleRadiusMaxM)) && Number(circleRadiusMaxM) > 0
    ? Number(circleRadiusMaxM)
    : DEFAULT_CIRCLE_RADIUS_M;
  for (const target of catalogueTargets ?? []) {
    if (!Array.isArray(target.coordinates) || target.coordinates.length !== 2) continue;
    const [lng, lat] = target.coordinates;
    if (!finite(lat, lng)) continue;
    if (target.kind === 'circle_center_marker') {
      bounds.extend(L.latLng(lat, lng).toBounds(radius * 2));
    } else {
      bounds.extend([lat, lng]);
    }
  }
  return bounds;
}

/** Whether Leaflet can fit these bounds: extended at least once, and every corner finite. */
export function isFittable(bounds: L.LatLngBounds): boolean {
  return bounds.isValid() && [bounds.getSouth(), bounds.getNorth(), bounds.getEast(), bounds.getWest()].every(Number.isFinite);
}

/**
 * Fits [map] on [bounds] as soon as the map has a size (at once when it has one already), then calls [onFitted].
 * Returns what stops a fit still waiting for the size (nothing to stop once it has run).
 */
export function fitWhenSized(map: L.Map, bounds: L.LatLngBounds, onFitted: () => void): (() => void) | null {
  const sized = () => {
    const size = map.getSize();
    return size.x > 0 && size.y > 0;
  };
  if (sized()) {
    map.fitBounds(bounds, { padding: [50, 50] });
    onFitted();
    return null;
  }
  const onResize = () => {
    if (!sized()) return;
    map.off('resize', onResize);
    map.fitBounds(bounds, { padding: [50, 50] });
    onFitted();
  };
  map.on('resize', onResize);
  return () => map.off('resize', onResize);
}
