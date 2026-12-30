import type { NavigationTaskCatalogueTarget, RouteData, Waypoint, Contestant } from '../../types';

// Pure route/catalogue-target selection logic extracted out of
// RouteRenderer.tsx so it can be unit-tested without pulling in Leaflet or
// React (see routeSelection.test.ts alongside this file). This is the
// decision logic behind "does the live map show the generic task route or
// the selected contestant's declared route" - keep it framework-free.

/**
 * The points of the route line: each waypoint's position, except that a procedure turn is drawn as its turn (the
 * waypoint's procedure_turn_points, which start and end at the waypoint), as the navigation map and the flight order do.
 */
export function routeLinePoints(waypoints: Waypoint[]): [number, number][] {
  const points: [number, number][] = [];
  waypoints
    .filter((waypoint) => waypoint.type !== 'dummy')
    .forEach((waypoint) => {
      if (waypoint.is_procedure_turn && waypoint.type !== 'ul' && waypoint.procedure_turn_points?.length) {
        points.push(...waypoint.procedure_turn_points);
      } else {
        points.push([waypoint.latitude, waypoint.longitude]);
      }
    });
  return points;
}

export function getUnknownLegHiddenStretchNames(route: RouteData): Set<string> {
  const hiddenStretchNames = new Set<string>();
  let onUnknownLegHiddenStretch = false;

  route.waypoints.forEach((waypoint: Waypoint) => {
    if (waypoint.type === 'ul') {
      onUnknownLegHiddenStretch = true;
      return;
    }

    if (!onUnknownLegHiddenStretch) {
      return;
    }

    if (waypoint.type === 'secret') {
      hiddenStretchNames.add(waypoint.name);
      return;
    }

    if (['tp', 'fp', 'isp', 'ifp', 'sp'].includes(waypoint.type)) {
      onUnknownLegHiddenStretch = false;
    }
  });

  return hiddenStretchNames;
}

export function buildUnknownLegRouteDataFromTargets(targets: NavigationTaskCatalogueTarget[], hiddenStretchNames: Set<string> = new Set()): RouteData | null {
  const hiddenGateNames = new Set(
    targets
      .filter((target) => target.kind === 'hidden_gate')
      .map((target) => target.name)
  );
  const segmentEntries = new Map<string, NavigationTaskCatalogueTarget[]>();
  targets
    .filter((target) => target.kind === 'catalogue_turnpoint' && target.segment_name)
    .filter((target) => !hiddenGateNames.has(target.name))
    .filter((target) => !hiddenStretchNames.has(target.name))
    .forEach((target) => {
      const key = target.segment_name as string;
      const existing = segmentEntries.get(key) || [];
      existing.push(target);
      segmentEntries.set(key, existing);
    });
  if (segmentEntries.size === 0) return null;

  const orderedSegments = [...segmentEntries.entries()].sort(([a], [b]) => a.localeCompare(b));
  const waypoints: Waypoint[] = [];
  orderedSegments.forEach(([, segmentTargets], segmentIndex) => {
    let previousIncludedPointWasBranch = false;
    segmentTargets.forEach((target, pointIndex) => {
      const [lng, lat] = target.coordinates;
      const isBranchPoint = Boolean(target.trigger_point_id);
      if (pointIndex > 0 && previousIncludedPointWasBranch && !isBranchPoint) {
        return;
      }
      waypoints.push({
        name: target.name,
        latitude: lat,
        longitude: lng,
        elevation: 0,
        width: 0,
        gate_line: [],
        gate_line_extended: [],
        time_check: false,
        gate_check: false,
        end_curved: false,
        type: pointIndex === 0 && segmentIndex > 0 ? 'isp' : 'tp',
        distance_next: 0,
        distance_previous: 0,
        bearing_next: 0,
        bearing_from_previous: 0,
        is_procedure_turn: false,
      });
      previousIncludedPointWasBranch = isBranchPoint;
    });
  });

  return {
    id: -1,
    name: 'Unknown legs visible route',
    use_procedure_turns: false,
    rounded_corners: false,
    corridor_width: 0,
    waypoints,
    takeoff_gates: [],
    landing_gates: [],
    prohibited_set: [],
    photo_set: [],
  };
}

// contestanttaskconfiguration.compiled_effective_route_payload's actual_route.waypoints
// (task_compiler.py's _build_unknown_legs_compiled_payload) are raw {name, type, coordinates}
// entries - coordinates in [lng, lat] order, like every other catalogue-target geometry in this
// payload - not full Waypoint objects. Casting them straight through left every waypoint.latitude/
// longitude undefined, which fed Leaflet a polyline of undefined points and crashed
// _projectLatlngs on first render (see routeSelection.test.ts for the regression case).
function waypointFromActualRouteEntry(entry: { name: string; type: string; coordinates: [number, number] }): Waypoint {
  const [longitude, latitude] = entry.coordinates;
  return {
    name: entry.name,
    type: entry.type,
    latitude,
    longitude,
    elevation: 0,
    width: 0,
    gate_line: [],
    time_check: false,
    gate_check: false,
    end_curved: false,
    distance_next: 0,
    distance_previous: 0,
    bearing_next: 0,
    bearing_from_previous: 0,
    is_procedure_turn: false,
  };
}

export const CIRCLE_SUBTYPE = 'circle';

/**
 * True for a circle task (2.A7), by its task subtype: a route of another task type may hold an unused circle marker.
 * Its catalogue's four circle markers are the task's whole geometry (the rings, the entry line and the legs,
 * RouteRenderer.tsx renderCircleTaskGeometry). A pilot's effective route only repeats them as SP, X, CM, WP without
 * times, so a selected pilot keeps the same drawing instead of gate lines.
 */
export function isCircleTask(taskSubtype: string | null | undefined): boolean {
  return taskSubtype === CIRCLE_SUBTYPE;
}

export const TURNPOINT_HUNT_SUBTYPES = ['turnpoint_hunt', 'limited_fuel_turnpoint_hunt'];

/** True for a turnpoint hunt (2.A6, 2.B2): no route, only compulsory points and targets. */
export function isTurnpointHunt(taskSubtype: string | null | undefined): boolean {
  return TURNPOINT_HUNT_SUBTYPES.includes(taskSubtype ?? '');
}

export const LIMITED_FUEL_TURNPOINT_HUNT_SUBTYPE = 'limited_fuel_turnpoint_hunt';

interface HuntSplit {
  onSequence: Waypoint[];
  offSequence: Waypoint[];
  compulsoryNames: Set<string>;
}

/**
 * A 2.B2 pilot's effective route holds every point that can score: the declared sequence, then the points it leaves
 * out, and without a declared sequence the compulsory points in time order with the targets after them. Only the
 * declared sequence is a route the pilot plans to fly. The rest is a list of points, without legs or times (their
 * times in the route are placeholders), so it is drawn as points. Null for any other task (2.A6 is flown in its
 * declared sequence, and its route is drawn whole), when nothing is off the sequence, or for a payload that is not a
 * hunt's.
 */
export function splitHuntRouteAtDeclaredSequence(
  payload: Record<string, any> | undefined,
  taskSubtype: string | null | undefined,
): HuntSplit | null {
  if (taskSubtype !== LIMITED_FUEL_TURNPOINT_HUNT_SUBTYPE) {
    return null;
  }
  if (!payload || !Array.isArray(payload.free_target_names) || !Array.isArray(payload.effective_waypoints)) {
    return null;
  }
  const declared = new Set<string>(Array.isArray(payload.declared_sequence) ? payload.declared_sequence : []);
  const waypoints = payload.effective_waypoints as Waypoint[];
  const offSequence = waypoints.filter((waypoint) => !declared.has(waypoint.name));
  if (offSequence.length === 0) {
    return null;
  }
  return {
    onSequence: waypoints.filter((waypoint) => declared.has(waypoint.name)),
    offSequence,
    compulsoryNames: new Set<string>(Array.isArray(payload.compulsory_point_names) ? payload.compulsory_point_names : []),
  };
}

export function getRenderedRoute(
  route: RouteData,
  taskCatalogueTargets: NavigationTaskCatalogueTarget[],
  contestants: Record<number, Contestant>,
  selectedContestantId: number | null,
  navTaskDisplaySecrets: boolean,
  displaySecrets: boolean,
  taskSubtype: string | null = null,
): RouteData {
  const isUnknownLegsTask = taskCatalogueTargets.some((target) => Boolean(target.segment_name)) || route.waypoints.some((waypoint: Waypoint) => waypoint.type === 'ul');
  const canSeeSecrets = navTaskDisplaySecrets && displaySecrets;
  const hiddenStretchNames = getUnknownLegHiddenStretchNames(route);

  if (isUnknownLegsTask && !canSeeSecrets) {
    const visibleRoute = buildUnknownLegRouteDataFromTargets(taskCatalogueTargets, hiddenStretchNames);
    if (visibleRoute) {
      return visibleRoute;
    }
  }

  if (selectedContestantId === null || isCircleTask(taskSubtype)) {
    return route;
  }

  const contestant = contestants[selectedContestantId];
  const payload = contestant?.compiled_effective_route_payload || {};
  const actualRoute = payload.actual_route;
  const actualWaypoints = Array.isArray(actualRoute?.waypoints) ? actualRoute.waypoints : [];
  if (actualWaypoints.length > 0) {
    return {
      ...route,
      waypoints: actualWaypoints.map(waypointFromActualRouteEntry),
    };
  }

  const effectiveWaypoints = payload.effective_waypoints;
  if (!Array.isArray(effectiveWaypoints) || effectiveWaypoints.length === 0) {
    return route;
  }

  const huntSplit = splitHuntRouteAtDeclaredSequence(payload, taskSubtype);
  if (huntSplit) {
    return { ...route, waypoints: huntSplit.onSequence };
  }

  return {
    ...route,
    waypoints: effectiveWaypoints as Waypoint[],
  };
}

export const CONTRACT_NAVIGATION_SUBTYPE = 'contract_navigation_time_controls';

/**
 * True when the catalogue points are drawn as "available points, not a route" (2.A3, no contestant selected): the
 * renderer then labels them and styles them apart from SP/MP/FP and from a declared route.
 */
export function isAvailablePointsView(taskSubtype: string | null | undefined, selectedContestantId: number | null): boolean {
  return taskSubtype === CONTRACT_NAVIGATION_SUBTYPE && selectedContestantId === null;
}

function isDrawableCataloguePoint(target: NavigationTaskCatalogueTarget): boolean {
  const kind = target.kind || 'catalogue_turnpoint';
  const [lng, lat] = target.coordinates ?? [];
  return kind === 'catalogue_turnpoint'
    && !target.trigger_point_id
    && !(target as { is_unknown_leg_trigger?: boolean }).is_unknown_leg_trigger
    && Number.isFinite(lng) && Number.isFinite(lat);
}

export function getRenderedCatalogueTargets(
  taskCatalogueTargets: NavigationTaskCatalogueTarget[],
  route: RouteData,
  contestants: Record<number, Contestant>,
  selectedContestantId: number | null,
  navTaskDisplaySecrets: boolean,
  displaySecrets: boolean,
  taskSubtype: string | null = null,
): NavigationTaskCatalogueTarget[] {
  if (selectedContestantId === null) {
    // 2.A3's general map shows the free (catalogue) turn points every pilot may choose from, as available points
    // without legs (see isAvailablePointsView). Only the catalogue points: the catalogue is public, the other kinds
    // (unknown-leg triggers, hidden gates, circle markers) are not part of it.
    if (taskSubtype === CONTRACT_NAVIGATION_SUBTYPE) {
      return taskCatalogueTargets.filter(isDrawableCataloguePoint);
    }
    return taskCatalogueTargets;
  }

  if (isCircleTask(taskSubtype)) {
    return taskCatalogueTargets;
  }

  const contestant = contestants[selectedContestantId];
  const payload = contestant?.compiled_effective_route_payload || {};
  const effectiveWaypoints = Array.isArray(payload.effective_waypoints) ? payload.effective_waypoints : [];
  const actualRoute = payload.actual_route;
  const actualRouteWaypoints = Array.isArray(actualRoute?.waypoints) ? actualRoute.waypoints : [];
  const isUnknownLegsSplit = payload.map_rendering_mode === 'unknown_legs_split';

  if (isUnknownLegsSplit) {
    return taskCatalogueTargets;
  }

  if (actualRouteWaypoints.length > 0 && Array.isArray(taskCatalogueTargets) && taskCatalogueTargets.length > 0) {
    return taskCatalogueTargets;
  }

  // A hunt's points off the declared sequence (all of them without one) are drawn as points, not as a route
  const huntSplit = splitHuntRouteAtDeclaredSequence(payload, taskSubtype);
  if (huntSplit) {
    return huntSplit.offSequence.map((waypoint) => ({
      name: waypoint.name,
      coordinates: [waypoint.longitude, waypoint.latitude] as [number, number],
      kind: huntSplit.compulsoryNames.has(waypoint.name) ? 'known_time_gate' as const : 'catalogue_turnpoint' as const,
    }));
  }

  // Selected-contestant mode should prefer the contestant's declaration-backed
  // effective route geometry over the generic task-level catalogue overlay.
  // This keeps 2.A3 / 2.A6 / 2.B2 live-map rendering aligned with the
  // declaration-backed route instead of showing the full authored catalogue.
  if (effectiveWaypoints.length > 0) {
    return [];
  }

  return taskCatalogueTargets;
}
