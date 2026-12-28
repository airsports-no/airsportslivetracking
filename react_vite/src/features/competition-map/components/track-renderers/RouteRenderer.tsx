import { useEffect, useRef } from 'react';
import L from 'leaflet';
import type { NavigationTask, Waypoint, Contestant, RouteData, NavigationTaskCatalogueTarget, Scorecard } from '../../types';
import { getUnknownLegHiddenStretchNames, getRenderedRoute, getRenderedCatalogueTargets, isAvailablePointsView, routeLinePoints } from './routeSelection';
import './WaypointLabel.css';
import { textLabel } from './textLabel';
import { waypointLabelText } from './waypointLabel';
import { gateTimesForLabels } from '../../utils/pokerRun';
import { isFittable, taskBounds } from './taskBounds';

function renderWaypointLabels(
    map: L.Map,
    waypoints: Waypoint[],
    contestants: Record<number, Contestant>,
    selectedContestantId: number | null,
    hiddenGatesTimed: boolean = true,
    taskType: string[] | string | null = null,
): L.Layer[] {
    const layers: L.Layer[] = [];
    const emptyIcon = L.divIcon({
        className: 'leaflet-div-icon-empty',
        html: '',
        iconSize: [0, 0],
        iconAnchor: [0, 0],
    });

    waypoints.forEach((waypoint: Waypoint) => {
        // A poker run's gates have no times (they can be flown in any order): no times in its labels
        const gateTimes = gateTimesForLabels(taskType, selectedContestantId !== null ? contestants[selectedContestantId]?.gate_times : null);
        const label = waypointLabelText(waypoint, gateTimes, hiddenGatesTimed);

        const anyWaypoint = waypoint as any;
        let position: L.LatLngExpression = [waypoint.latitude, waypoint.longitude]; // Fallback position
        let tooltipDirection: L.TooltipOptions['direction'] = 'top'; // Fallback direction
        let tooltipOffset: L.PointTuple = [0, -10]; // Fallback offset

        const X_OFFSET = 0;
        const Y_OFFSET = 10;

        if (anyWaypoint.outer_corner_position && anyWaypoint.outer_corner_position.length >= 3) {
            position = anyWaypoint.outer_corner_position[0];
            const horizontalMultiplier = anyWaypoint.outer_corner_position[1]; // e.g., +1 or -1
            const verticalMultiplier = anyWaypoint.outer_corner_position[2];   // e.g., +1 or -1

            if(horizontalMultiplier > 0) tooltipDirection = 'right';
            if(horizontalMultiplier < 0) tooltipDirection = 'left';

            const offsetX = horizontalMultiplier * X_OFFSET;
            const offsetY = verticalMultiplier * Y_OFFSET;

            tooltipOffset = [offsetX, offsetY];
        }

        const tooltipOptions: L.TooltipOptions = {
            permanent: true,
            direction: tooltipDirection,
            offset: tooltipOffset,
            className: 'waypoint-label'
        };

        const marker = L.marker(position, {
            icon: emptyIcon, // Use a completely transparent icon
        }).addTo(map);

        marker.bindTooltip(textLabel(label), tooltipOptions);

        layers.push(marker);
    });
    return layers;
}

interface Props {
  map: L.Map | null;
  route: RouteData | null;
  taskCatalogueTargets?: NavigationTaskCatalogueTarget[];
  // Only circle_radius_min_m/max_m are read from this - they live on the
  // Scorecard, not task_config, which never carries them (see
  // CircleCalculator's own lookup and map_plotter.plot_catalogue_targets).
  scorecard?: Scorecard;
  taskType: string[] | null;
  taskSubtype?: string | null;
  // False where a hidden gate's time never scores (2.A1): its label then shows no required time
  hiddenGatesTimed?: boolean;
  navTaskDisplaySecrets: boolean;
  displaySecrets: boolean; // User preference
  contestants: Record<number, Contestant>; // Add this
  selectedContestantId: number | null; // Add this
  isInitialLoad: boolean; // New prop
  onMapFit: (fitted: boolean) => void; // New prop
}

// From precisionRenderer.js
// Gates are drawn as their gate lines for every task type, CIMA included, so the map shows exactly where the time is
// scored. Only the flight order's PDF map draws CIMA waypoints as circles (map_plotter.py). A gate without a gate
// line still gets a visible circle.
const GATE_WITHOUT_LINE_STYLE = { radius: 8, color: 'blue', weight: 2, fillColor: 'white', fillOpacity: 0 };

function renderGateLines(map: L.Map, gates: Waypoint[]): L.Layer[] {
  return gates.map((gate: Waypoint) =>
    gate.gate_line?.length >= 2
      ? L.polyline(gate.gate_line, { color: "blue" }).addTo(map)
      : L.circleMarker([gate.latitude, gate.longitude], GATE_WITHOUT_LINE_STYLE).addTo(map),
  );
}

// The points strictly between start and end of a quadratic Bezier curve, as the route editor draws curved legs
function quadraticCurve(start: [number, number], control: [number, number], end: [number, number], steps = 20): L.LatLngExpression[] {
  const points: L.LatLngExpression[] = [];
  for (let step = 1; step < steps; step += 1) {
    const t = step / steps;
    const a = (1 - t) * (1 - t);
    const b = 2 * (1 - t) * t;
    const c = t * t;
    points.push([a * start[0] + b * control[0] + c * end[0], a * start[1] + b * control[1] + c * end[1]]);
  }
  return points;
}

// The line into [target] after [previous] when the leg is curved: to the curve's start first if that is not the
// previous point drawn (a hidden gate left out of this view), then along the curve. Nothing for a straight leg.
function curveInto(target: NavigationTaskCatalogueTarget, previous: NavigationTaskCatalogueTarget): L.LatLngExpression[] {
  if (!target.curve_control) return [];
  const [startLng, startLat] = target.curve_start ?? previous.coordinates;
  const [controlLng, controlLat] = target.curve_control;
  const [lng, lat] = target.coordinates;
  const [previousLng, previousLat] = previous.coordinates;
  const viaHiddenStart: L.LatLngExpression[] =
    startLat === previousLat && startLng === previousLng ? [] : [[startLat, startLng]];
  return [...viaHiddenStart, ...quadraticCurve([startLat, startLng], [controlLat, controlLng], [lat, lng])];
}

function renderPrecisionRoute(
  map: L.Map,
  route: RouteData,
  navTaskDisplaySecrets: boolean,
  displaySecrets: boolean,
  taskCatalogueTargets: NavigationTaskCatalogueTarget[] = [],
  taskSubtype: string | null = null,
  hasSelectedContestant: boolean = false,
): L.Layer[] {
  const layers: L.Layer[] = [];
  // 2.A3's GENERAL (no contestant selected) map shows only the gates of the
  // three backbone waypoints, with no connecting lines and no freeway
  // points. Once a contestant is selected, the full declared route (already
  // substituted in by getRenderedRoute) renders normally below.
  const isContractNavigationGeneralView = taskSubtype === 'contract_navigation_time_controls' && !hasSelectedContestant;

  if (isContractNavigationGeneralView) {
    return renderGateLines(map, route.waypoints.filter((waypoint: Waypoint) => waypoint.type !== 'dummy'));
  }

  route.waypoints.filter((waypoint: Waypoint) => {
    return waypoint.type === 'sp' && waypoint.gate_line_extended
  }).forEach((gate: Waypoint) => {
    layers.push(L.polyline(gate.gate_line_extended!, {
        color: "blue",
        dashArray: "4 8"
    }).addTo(map));
  });

  const canSeeSecrets = navTaskDisplaySecrets && displaySecrets;
  const isUnknownLegs = taskCatalogueTargets.some((target) => Boolean(target.segment_name)) || route.waypoints.some((waypoint: Waypoint) => waypoint.type === 'ul');
  const hiddenStretchNames = getUnknownLegHiddenStretchNames(route);
  const routeTypeByName = new Map(route.waypoints.map((waypoint: Waypoint) => [waypoint.name, waypoint.type]));

  if (isUnknownLegs) {
    const hiddenGateNames = new Set(
      taskCatalogueTargets
        .filter((target) => target.kind === 'hidden_gate')
        .map((target) => target.name)
    );
    if (canSeeSecrets) {
      // Secrets-shown draws the real backbone (including hidden points) as the solid
      // true route. The dummy misdirection branch(es) are NOT part of this line - they're
      // drawn separately, dashed/gray, by renderUnknownLegDummyBranches below, so an
      // organizer can see both the true route and what the contestant was shown without
      // confusing the two (matching the route editor's own trigger + dashed-branch styling).
      const actualTrack: L.LatLngExpression[] = route.waypoints
        .filter((waypoint: Waypoint) => waypoint.type !== 'dummy')
        .map((waypoint: Waypoint) => [waypoint.latitude, waypoint.longitude] as L.LatLngExpression);
      if (actualTrack.length >= 2) {
        layers.push(L.polyline(actualTrack, { color: "blue" }).addTo(map));
      }
      // The real route's gates, unknown-leg and secret gates included, as gate lines like every other task type:
      // renderCatalogueTargets leaves out its own markers for these points.
      // (Those without a gate line keep their catalogue marker instead)
      layers.push(...renderGateLines(map, route.waypoints.filter((waypoint: Waypoint) => (waypoint.gate_check || waypoint.time_check) && waypoint.type !== 'dummy' && waypoint.gate_line?.length >= 2)));
    } else {
      const segments = new Map<string, NavigationTaskCatalogueTarget[]>();
      taskCatalogueTargets
        .filter((target) => target.kind === 'catalogue_turnpoint' && target.segment_name)
        .filter((target) => !hiddenGateNames.has(target.name))
        .filter((target) => !hiddenStretchNames.has(target.name))
        .forEach((target) => {
          const key = target.segment_name as string;
          const existing = segments.get(key) || [];
          existing.push(target);
          segments.set(key, existing);
        });
      segments.forEach((segmentTargets) => {
        const visibleSegmentTargets = segmentTargets.filter((target) => routeTypeByName.get(target.name) !== 'secret');
        // A leg that is curved in the route is drawn curved: its own points are secret waypoints, left out here
        const track: L.LatLngExpression[] = [];
        visibleSegmentTargets.forEach((target, index) => {
          const [lng, lat] = target.coordinates;
          if (index > 0) track.push(...curveInto(target, visibleSegmentTargets[index - 1]));
          track.push([lat, lng]);
        });
        if (track.length >= 2) {
          layers.push(L.polyline(track, { color: "blue" }).addTo(map));
        }
      });
    }
    return layers;
  }

  const filterWaypoints = () => route.waypoints.filter((waypoint: Waypoint) => {
    return ((waypoint.gate_check || waypoint.time_check) && (canSeeSecrets || waypoint.type !== 'secret') && waypoint.type!=="dummy")
  });

  layers.push(...renderGateLines(map, filterWaypoints()));

  // The procedure turns are drawn in the line, as on the navigation map
  const path = routeLinePoints(route.waypoints);

  if (path.length >= 2) {
    layers.push(L.polyline(path, {
        color: "blue"
    }).addTo(map));
  }

  return layers;
}

// From airsportsRenderer.js
function renderAirsportsRoute(map: L.Map, route: RouteData, isAnr: boolean, navTaskDisplaySecrets: boolean, displaySecrets: boolean): L.Layer[] {
    const layers: L.Layer[] = [];
    
    if (route.corridor_polygon) {
        const polygon = route.corridor_polygon.map((p: any) => [p.lat, p.lng] as [number, number]);
        // Use L.polygon instead of L.polyline to ensure the corridor is closed
        layers.push(L.polygon(polygon, { color: "blue", fill: false, weight: 2 }).addTo(map));
    }

    const filterWaypoints = () => {
        if (isAnr) {
            return route.waypoints.filter((w: Waypoint) => w.type === 'sp' || w.type === 'fp');
        }
        return route.waypoints.filter((w: Waypoint) => ((w.gate_check || w.time_check) && ((navTaskDisplaySecrets && displaySecrets) || w.type !== 'secret') && w.type!=="dummy"));
    }

    filterWaypoints().forEach((gate: Waypoint) => {
        const isSpFp = isAnr && (gate.type === 'sp' || gate.type === 'fp');
        layers.push(L.polyline(gate.gate_line, { 
            color: isSpFp ? "red" : "blue",
            weight: isSpFp ? 5 : 3
        }).addTo(map));
    });

    return layers;
}

// From landingRenderer.js
function renderLandingRoute(map: L.Map, route: RouteData): L.Layer[] {
    const layers: L.Layer[] = [];
    for(const gate of route.landing_gates) {
        layers.push(L.polyline(gate.gate_line, {
            color: "blue"
        }).addTo(map));
    }
    return layers;
}


// From pokerRenderer.js
function renderPokerRoute(map: L.Map, route: RouteData): L.Layer[] {
    const layers: L.Layer[] = [];
    
    // 1. Draw circles for waypoints
    route.waypoints.forEach((waypoint: Waypoint) => {
        if (waypoint.type !== 'dummy') {
            // width is in NM, convert half-width to meters for Leaflet circle radius
            const radiusMeters = (waypoint.width / 2) * 1852;
            layers.push(L.circle([waypoint.latitude, waypoint.longitude], {
                radius: radiusMeters,
                color: "blue",
                weight: 2,
                fillOpacity: 0.1
            }).addTo(map));
        }
    });

    // 2. Draw the route line
    const path: L.LatLngExpression[] = route.waypoints
        .filter(wp => wp.type !== 'dummy')
        .map(wp => [wp.latitude, wp.longitude]);
    
    if (path.length > 1) {
        layers.push(L.polyline(path, { color: "blue", weight: 2, opacity: 0.5 }).addTo(map));
    }

    return layers;
}


function renderCatalogueTargets(map: L.Map, targets: NavigationTaskCatalogueTarget[], showUnknownLegOverlays: boolean, options: { labelCatalogueTurnpoints?: boolean; gateLineWaypointNames?: Set<string>; availablePoints?: boolean } = {}): L.Layer[] {
  const layers: L.Layer[] = [];
  const hiddenGateNames = new Set(
    targets
      .filter((target) => (target.kind || 'catalogue_turnpoint') === 'hidden_gate')
      .map((target) => target.name)
  );
  type MarkerStyle = { radius: number; color: string; fillColor: string; fillOpacity: number; shape?: 'circle' | 'square' | 'diamond'; html?: string; className?: string };
  const markerStyleByKind: Record<string, MarkerStyle> = {
    catalogue_turnpoint: { radius: 8, color: 'blue', fillColor: 'white', fillOpacity: 0 },
    circle_center_marker: { radius: 7, color: '#7c3aed', fillColor: '#7c3aed', fillOpacity: 0.2 },
    circle_start_marker: { radius: 8, color: '#16a34a', fillColor: 'white', fillOpacity: 0 },
    circle_entry_marker: { radius: 8, color: '#ea580c', fillColor: '#ea580c', fillOpacity: 0.15, html: '▶', className: 'text-xs font-bold text-orange-600' },
    circle_exit_marker: { radius: 8, color: '#dc2626', fillColor: 'white', fillOpacity: 0, shape: 'square' },
    unknown_leg_trigger: { radius: 8, color: '#6b7280', fillColor: '#6b7280', fillOpacity: 0.2, shape: 'diamond' },
    unknown_leg_connector_end: { radius: 7, color: '#9ca3af', fillColor: '#9ca3af', fillOpacity: 0.15 },
    hidden_gate: { radius: 7, color: '#7c3aed', fillColor: '#7c3aed', fillOpacity: 0.18, shape: 'square' },
  };
  // Matches the route editor's dummy_branch_waypoint styling (renderers.ts's
  // getRoutePointMarkerStyle/'#9ca3af') so a dummy-branch waypoint reads the same way in
  // both places once secrets are shown.
  // 2.A3's general map: the free points a pilot may declare. A small amber ring, a different colour from the blue
  // route and gates and from the grey/purple unknown-leg markers, with no line between them.
  const AVAILABLE_POINT_STYLE: MarkerStyle = { radius: 6, color: '#d97706', fillColor: '#f59e0b', fillOpacity: 0.35 };
  const DUMMY_BRANCH_STYLE: MarkerStyle = { radius: 7, color: '#9ca3af', fillColor: '#9ca3af', fillOpacity: 0.25 };

  targets.forEach((target) => {
    const kind = target.kind || 'catalogue_turnpoint';
    if (!showUnknownLegOverlays && (kind === 'unknown_leg_trigger' || kind === 'unknown_leg_connector_end' || kind === 'hidden_gate')) {
      return;
    }
    if (kind === 'unknown_leg_connector_end') {
      return;
    }
    // Drawn as its gate line by renderPrecisionRoute instead (the label still comes from the target)
    const hasGateLine = (kind === 'unknown_leg_trigger' || kind === 'hidden_gate' || (kind === 'catalogue_turnpoint' && !target.trigger_point_id))
      && Boolean(options.gateLineWaypointNames?.has(target.name));
    if (kind === 'catalogue_turnpoint' && (((target as any).is_unknown_leg_trigger) || hiddenGateNames.has(target.name))) {
      return;
    }
    // Dummy-branch waypoints (identified by trigger_point_id) exist to obfuscate the
    // contestant-facing "secrets hidden" view, where they render with the plain
    // catalogue_turnpoint style so they're indistinguishable from the real route - that's
    // the point of the misdirection. Once secrets are shown, style them distinctly instead
    // of hiding them, so an organizer can see exactly what the contestant was shown.
    const isDummyBranchWaypoint = kind === 'catalogue_turnpoint' && Boolean(target.trigger_point_id);

    const [lng, lat] = target.coordinates;
    const style = options.availablePoints
      ? AVAILABLE_POINT_STYLE
      : (isDummyBranchWaypoint && showUnknownLegOverlays)
        ? DUMMY_BRANCH_STYLE
        : (markerStyleByKind[kind] || markerStyleByKind.catalogue_turnpoint);
    let layer: L.Layer;

    if (hasGateLine) {
      layer = L.marker([lat, lng], {
        icon: L.divIcon({ className: 'leaflet-div-icon-empty', html: '', iconSize: [0, 0], iconAnchor: [0, 0] }),
      }).addTo(map);
    } else if (style.html) {
      const marker = L.marker([lat, lng], {
        icon: L.divIcon({
          className: 'leaflet-div-icon-empty',
          html: `<div class="${style.className}">${style.html}</div>`,
          iconSize: [18, 18],
          iconAnchor: [9, 9],
        }),
      }).addTo(map);
      layer = marker;
    } else if (style.shape === 'square') {
      const marker = L.rectangle(
        [
          [lat - 0.00035, lng - 0.00035],
          [lat + 0.00035, lng + 0.00035],
        ],
        {
          color: style.color,
          weight: 2,
          fillOpacity: style.fillOpacity,
          fillColor: style.fillColor,
        }
      ).addTo(map);
      layer = marker;
    } else if (style.shape === 'diamond') {
      const marker = L.polygon(
        [
          [lat - 0.00042, lng],
          [lat, lng + 0.00042],
          [lat + 0.00042, lng],
          [lat, lng - 0.00042],
        ],
        {
          color: style.color,
          weight: 2,
          fillOpacity: style.fillOpacity,
          fillColor: style.fillColor,
        }
      ).addTo(map);
      layer = marker;
    } else {
      const marker = L.circleMarker([lat, lng], {
        radius: style.radius,
        color: style.color,
        weight: 2,
        fillColor: style.fillColor,
        fillOpacity: style.fillOpacity,
      }).addTo(map);
      layer = marker;
    }

    if (kind !== 'catalogue_turnpoint' || options.labelCatalogueTurnpoints || options.availablePoints) {
      (layer as any).bindTooltip(textLabel(target.name), {
        permanent: true,
        direction: 'right',
        offset: [8, 0],
        className: options.availablePoints ? 'waypoint-label available-point-label' : 'waypoint-label'
      });
    }
    layers.push(layer);
  });

  return layers;
}

// Draws each unknown-leg trigger's dummy misdirection branch as a dashed line from the
// trigger point through its (possibly multi-point) dummy branch waypoints, in the same
// dashed-gray style the route editor uses for these (renderers.ts's branchLineGroups). Only
// called when secrets are shown - this is the "here's what the contestant was actually shown"
// overlay alongside the true-route backbone drawn elsewhere.
function renderUnknownLegDummyBranches(map: L.Map, targets: NavigationTaskCatalogueTarget[]): L.Layer[] {
  const layers: L.Layer[] = [];
  const triggerByPointId = new Map<string, NavigationTaskCatalogueTarget>();
  targets
    .filter((target) => target.kind === 'unknown_leg_trigger' && target.trigger_point_id)
    .forEach((target) => triggerByPointId.set(target.trigger_point_id as string, target));

  const branchesByPointId = new Map<string, NavigationTaskCatalogueTarget[]>();
  targets
    .filter((target) => target.kind === 'catalogue_turnpoint' && target.trigger_point_id)
    .forEach((target) => {
      const key = target.trigger_point_id as string;
      const existing = branchesByPointId.get(key) || [];
      existing.push(target);
      branchesByPointId.set(key, existing);
    });

  branchesByPointId.forEach((branchTargets, triggerPointId) => {
    const trigger = triggerByPointId.get(triggerPointId);
    if (!trigger) return;
    const orderedBranch = [...branchTargets].sort((a, b) => (a.branch_sequence ?? 0) - (b.branch_sequence ?? 0));
    const [triggerLng, triggerLat] = trigger.coordinates;
    const points: L.LatLngExpression[] = [[triggerLat, triggerLng]];
    // A curved dummy leg follows its curve (curve_control, from the trigger or the previous branch point)
    let previous: NavigationTaskCatalogueTarget = trigger;
    orderedBranch.forEach((target) => {
      const [lng, lat] = target.coordinates;
      points.push(...curveInto(target, previous));
      points.push([lat, lng]);
      previous = target;
    });
    if (points.length >= 2) {
      layers.push(L.polyline(points, { color: '#9ca3af', weight: 3, dashArray: '8 6' }).addTo(map));
    }
  });

  return layers;
}

// Entry/exit circle markers are only populated once a contestant actually crosses them, so
// their `coordinates` can be missing/null at render time despite the (optimistic) TS type -
// guards against building L.circle/L.polyline from a NaN/undefined coordinate pair, which
// Leaflet doesn't validate itself and would otherwise surface much later as an opaque
// "Invalid LatLng object: (NaN, NaN)" crash out of map.fitBounds (Sentry JAVASCRIPT-REACT-A).
function hasValidCoordinates(target: NavigationTaskCatalogueTarget | undefined): target is NavigationTaskCatalogueTarget {
  if (!target || !Array.isArray(target.coordinates) || target.coordinates.length !== 2) {
    return false;
  }
  const [lng, lat] = target.coordinates;
  return Number.isFinite(lng) && Number.isFinite(lat);
}

function renderCircleTaskGeometry(map: L.Map, targets: NavigationTaskCatalogueTarget[], scorecard?: Scorecard): L.Layer[] {
  const layers: L.Layer[] = [];
  const byKind = new Map((targets || []).map((target) => [target.kind, target]));
  const center = byKind.get('circle_center_marker');
  const start = byKind.get('circle_start_marker');
  const entry = byKind.get('circle_entry_marker');
  const exit = byKind.get('circle_exit_marker');

  if (!hasValidCoordinates(center)) {
    return layers;
  }

  const [centerLng, centerLat] = center.coordinates;
  const minRadiusM = Number(scorecard?.circle_radius_min_m ?? 200);
  const maxRadiusM = Number(scorecard?.circle_radius_max_m ?? 750);
  if (!Number.isFinite(minRadiusM) || !Number.isFinite(maxRadiusM)) {
    return layers;
  }

  const innerBoundary = L.circle([centerLat, centerLng], {
    radius: minRadiusM,
    color: '#16a34a',
    weight: 2,
    dashArray: '6 6',
    fill: false,
  }).addTo(map);
  const outerBoundary = L.circle([centerLat, centerLng], {
    radius: maxRadiusM,
    color: '#dc2626',
    weight: 2,
    dashArray: '10 6',
    fill: false,
  }).addTo(map);
  layers.push(innerBoundary, outerBoundary);

  const segmentStyle = { color: '#2563eb', weight: 3, dashArray: '8 6' };
  const spokeStyle = { color: '#7c3aed', weight: 2, dashArray: '4 4' };
  const validStart = hasValidCoordinates(start) ? start : undefined;
  const validEntry = hasValidCoordinates(entry) ? entry : undefined;
  const validExit = hasValidCoordinates(exit) ? exit : undefined;
  if (validStart && validEntry) {
    const [startLng, startLat] = validStart.coordinates;
    const [entryLng, entryLat] = validEntry.coordinates;
    layers.push(L.polyline([[startLat, startLng], [entryLat, entryLng]], segmentStyle).addTo(map));
  }
  if (validEntry) {
    const [entryLng, entryLat] = validEntry.coordinates;
    layers.push(L.polyline([[entryLat, entryLng], [centerLat, centerLng]], spokeStyle).addTo(map));
  }
  if (validExit) {
    const [exitLng, exitLat] = validExit.coordinates;
    layers.push(L.polyline([[centerLat, centerLng], [exitLat, exitLng]], spokeStyle).addTo(map));
  }

  return layers;
}

export default function RouteRenderer({ map, route, taskCatalogueTargets, scorecard, taskType, taskSubtype, hiddenGatesTimed = true, navTaskDisplaySecrets, displaySecrets, contestants, selectedContestantId, isInitialLoad, onMapFit }: Props) {
  const layersRef = useRef<L.Layer[]>([]);

  useEffect(() => {
    if (!map || !route || !taskType) return;

    const canSeeSecrets = navTaskDisplaySecrets && displaySecrets;

    const renderedRoute = getRenderedRoute(
      route,
      taskCatalogueTargets || [],
      contestants,
      selectedContestantId,
      navTaskDisplaySecrets,
      displaySecrets,
      taskSubtype ?? null,
    );
    const renderedCatalogueTargets = getRenderedCatalogueTargets(
      taskCatalogueTargets || [],
      renderedRoute,
      contestants,
      selectedContestantId,
      navTaskDisplaySecrets,
      displaySecrets,
      taskSubtype ?? null,
    );

    // Clear previous layers
    layersRef.current.forEach(layer => layer.remove());
    layersRef.current = [];

    let layers: L.Layer[] = [];
    const routeGeometryTargets = taskCatalogueTargets || [];

    if (taskType.includes("poker")) {
        layers = layers.concat(renderPokerRoute(map, renderedRoute));
    } else if (taskType.includes("precision")) {
      layers = layers.concat(renderPrecisionRoute(
        map, renderedRoute, navTaskDisplaySecrets, displaySecrets, routeGeometryTargets,
        taskSubtype ?? null, selectedContestantId !== null,
      ));
    }
    if (taskType.includes("airsports") || taskType.includes("airsportchallenge")) {
      layers = layers.concat(renderAirsportsRoute(map, renderedRoute, false, navTaskDisplaySecrets, displaySecrets));
    }
    if (taskType.includes("anr_corridor")) {
      layers = layers.concat(renderAirsportsRoute(map, renderedRoute, true, navTaskDisplaySecrets, displaySecrets));
    }
    if (taskType.includes("landing")) {
      layers = layers.concat(renderLandingRoute(map, renderedRoute));
    }
    if (renderedCatalogueTargets.length > 0) {
      const showUnknownLegOverlays = canSeeSecrets;
      const isUnknownLegsTask = (taskCatalogueTargets || []).some((target) => Boolean(target.segment_name));
      layers = layers.concat(renderCatalogueTargets(map, renderedCatalogueTargets, showUnknownLegOverlays, {
        labelCatalogueTurnpoints: isUnknownLegsTask,
        availablePoints: isAvailablePointsView(taskSubtype, selectedContestantId),
        // renderPrecisionRoute draws these as gate lines when the real route is shown
        gateLineWaypointNames: isUnknownLegsTask && showUnknownLegOverlays && taskType.includes("precision")
          ? new Set(renderedRoute.waypoints.filter((w: Waypoint) => (w.gate_check || w.time_check) && w.type !== 'dummy' && w.gate_line?.length >= 2).map((w: Waypoint) => w.name))
          : undefined,
      }));
      if (showUnknownLegOverlays && isUnknownLegsTask) {
        layers = layers.concat(renderUnknownLegDummyBranches(map, renderedCatalogueTargets));
      }
      const circleTargets = renderedCatalogueTargets.filter((target) => target.kind?.startsWith('circle_'));
      if (circleTargets.length > 0) {
        layers = layers.concat(renderCircleTaskGeometry(map, circleTargets, scorecard));
      }
    }
    
    const waypointsToLabel = renderedRoute.waypoints.filter((w: Waypoint) => {
        const isUnknownLegsTask = (taskCatalogueTargets || []).some((target) => Boolean(target.segment_name));
        const isUnknownLeg = w.type === "ul";
        if (isUnknownLegsTask) {
            return false;
        }
        const canSeeSecrets = navTaskDisplaySecrets && displaySecrets;
        const showUnknownLegOverlays = canSeeSecrets;
        return (w.gate_check || w.time_check) && ((canSeeSecrets && (showUnknownLegOverlays || !isUnknownLeg)) || (w.type !== 'secret' && !isUnknownLeg)) && w.type !== "dummy";
    });
    layers = layers.concat(renderWaypointLabels(map, waypointsToLabel, contestants, selectedContestantId, hiddenGatesTimed, taskType));

    layersRef.current = layers;

    const ZOOM_THRESHOLD = 9;
    const handleZoom = () => {
        if (map.getZoom() < ZOOM_THRESHOLD) {
            map.getContainer().classList.add('hide-waypoint-labels');
        } else {
            map.getContainer().classList.remove('hide-waypoint-labels');
        }
    };

    map.on('zoomend', handleZoom);
    handleZoom(); // Initial check

    let pendingFitCleanup: (() => void) | null = null;
    // A task without a route (2.A6, 2.A7, 2.B2, 2.B3...) may draw nothing here: its zones (the landing area among
    // them), take-off and landing gates and targets are what the map should open on.
    const fitBounds = layers.length > 0 ? new L.FeatureGroup(layers).getBounds() : L.latLngBounds([]);
    if (renderedRoute.waypoints.length === 0) {
        const extra = taskBounds(route, taskCatalogueTargets || [], scorecard?.circle_radius_max_m);
        if (extra.isValid()) fitBounds.extend(extra);
    }
    if (fitBounds.isValid() && isInitialLoad) {
        const bounds = fitBounds;
        // bounds.isValid() only checks that the bounds were ever extended - it does not check
        // that the resulting corners are finite, so a single layer built from a bad coordinate
        // (e.g. a malformed catalogue-target marker) can pass isValid() yet still crash
        // map.fitBounds() -> ...unproject() with "Invalid LatLng object: (NaN, NaN)" (Sentry
        // JAVASCRIPT-REACT-A), taking down the whole map via the page's error boundary.
        const boundsAreFinite = isFittable(bounds);
        // Finite bounds aren't enough: Leaflet derives the zoom by dividing by the map's pixel
        // size, so fitting while the container is still 0x0 (not laid out yet, e.g. iOS Safari)
        // yields a NaN centre and the same "Invalid LatLng object: (NaN, NaN)" crash. Wait for
        // the first real size instead.
        const fitWhenSized = () => {
            const size = map.getSize();
            if (size.x > 0 && size.y > 0) {
                map.off('resize', fitWhenSized);
                map.fitBounds(bounds, { padding: [50, 50] });
            }
        };
        if (boundsAreFinite) {
            const size = map.getSize();
            if (size.x > 0 && size.y > 0) {
                map.fitBounds(bounds, { padding: [50, 50] });
            } else {
                map.on('resize', fitWhenSized);
                pendingFitCleanup = () => map.off('resize', fitWhenSized);
            }
        } else {
            console.warn('RouteRenderer: skipping initial map.fitBounds - computed bounds are not finite', bounds);
        }
        onMapFit(true); // Signal that initial fit has occurred (or been skipped) either way
    }


    return () => {
      layersRef.current.forEach(layer => layer.remove());
      layersRef.current = [];
      map.off('zoomend', handleZoom);
      pendingFitCleanup?.();
      map.getContainer().classList.remove('hide-waypoint-labels');
    };
  }, [map, route, taskCatalogueTargets, scorecard, taskType, taskSubtype, hiddenGatesTimed, navTaskDisplaySecrets, displaySecrets, contestants, selectedContestantId, isInitialLoad, onMapFit]);

  return null;
}
