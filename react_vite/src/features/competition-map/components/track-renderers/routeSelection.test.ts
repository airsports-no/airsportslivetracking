import { getUnknownLegHiddenStretchNames, buildUnknownLegRouteDataFromTargets, getRenderedRoute, getRenderedCatalogueTargets, isAvailablePointsView, isCircleTask, isTurnpointHunt, routeLinePoints, splitHuntRouteAtDeclaredSequence } from './routeSelection';
import type { Contestant, NavigationTaskCatalogueTarget, RouteData, Waypoint } from '../../types';

// This file locks in the decision logic behind "the live map always shows
// the contestant's declared route when a contestant is selected" (and the
// generic base route otherwise) - see the route-flow review that motivated
// extracting this module. Every expected value below is derived from
// reading the implementation, not from running it and copying the output.

function makeWaypoint(overrides: Partial<Waypoint> & { name: string; type: string }): Waypoint {
  return {
    latitude: 60,
    longitude: 11,
    elevation: 0,
    width: 0,
    gate_line: [],
    gate_line_extended: [],
    time_check: false,
    gate_check: false,
    end_curved: false,
    distance_next: 0,
    distance_previous: 0,
    bearing_next: 0,
    bearing_from_previous: 0,
    is_procedure_turn: false,
    ...overrides,
  };
}

function makeRoute(waypoints: Waypoint[]): RouteData {
  return {
    id: 1,
    name: 'Base task route',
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

function makeContestant(id: number, compiled_effective_route_payload?: Record<string, any>): Contestant {
  return {
    id,
    contest_id: 1,
    compiled_effective_route_payload,
    team: {} as Contestant['team'],
    contestanttrack: {} as Contestant['contestanttrack'],
    contestant_number: id,
    track_version: 1,
    score_version: 1,
    air_speed: 100,
    wind_speed: 0,
    wind_direction: 0,
    navigation_task: {} as Contestant['navigation_task'],
    takeoff_time: '',
    tracker_start_time: '',
    finished_by_time: '',
    has_crossed_starting_line: false,
  };
}

describe('getUnknownLegHiddenStretchNames', () => {
  it('returns an empty set when the route has no unknown-leg waypoint', () => {
    const route = makeRoute([makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'FP', type: 'fp' })]);
    expect(getUnknownLegHiddenStretchNames(route)).toEqual(new Set());
  });

  it('returns an empty set when a ul waypoint is immediately followed by a closing type', () => {
    const route = makeRoute([
      makeWaypoint({ name: 'SP', type: 'sp' }),
      makeWaypoint({ name: 'TRG1', type: 'ul' }),
      makeWaypoint({ name: 'FP', type: 'fp' }),
    ]);
    expect(getUnknownLegHiddenStretchNames(route)).toEqual(new Set());
  });

  it('collects every secret waypoint between a ul and the next closing waypoint', () => {
    const route = makeRoute([
      makeWaypoint({ name: 'SP', type: 'sp' }),
      makeWaypoint({ name: 'TRG1', type: 'ul' }),
      makeWaypoint({ name: 'SEC1', type: 'secret' }),
      makeWaypoint({ name: 'SEC2', type: 'secret' }),
      makeWaypoint({ name: 'FP', type: 'fp' }),
    ]);
    expect(getUnknownLegHiddenStretchNames(route)).toEqual(new Set(['SEC1', 'SEC2']));
  });

  it('closes the hidden stretch on isp/ifp/tp too, not just sp/fp', () => {
    const route = makeRoute([
      makeWaypoint({ name: 'TRG1', type: 'ul' }),
      makeWaypoint({ name: 'SEC1', type: 'secret' }),
      makeWaypoint({ name: 'TP1', type: 'tp' }),
      makeWaypoint({ name: 'SEC2', type: 'secret' }), // outside any open stretch, must be ignored
    ]);
    expect(getUnknownLegHiddenStretchNames(route)).toEqual(new Set(['SEC1']));
  });
});

describe('getRenderedRoute', () => {
  const baseRoute = makeRoute([makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'MP', type: 'tp' }), makeWaypoint({ name: 'FP', type: 'fp' })]);

  it('returns the base route unchanged when no contestant is selected', () => {
    const result = getRenderedRoute(baseRoute, [], {}, null, false, false);
    expect(result).toBe(baseRoute);
  });

  it('substitutes actual_route.waypoints when present, even if effective_waypoints also exist', () => {
    // Real backend shape (task_compiler.py's _build_unknown_legs_compiled_payload): raw
    // {name, type, coordinates} entries in [lng, lat] order, not full Waypoint objects -
    // getRenderedRoute must convert coordinates into latitude/longitude rather than casting
    // them through unchanged (a prior version did exactly that, feeding Leaflet a polyline of
    // undefined points and crashing _projectLatlngs the moment a contestant was selected).
    const actualRouteWaypoints = [
      { name: 'SP', type: 'sp', coordinates: [11, 60] as [number, number] },
      { name: 'TRG1', type: 'ul', coordinates: [11.2, 60.2] as [number, number] },
      { name: 'FP', type: 'fp', coordinates: [11.5, 60.5] as [number, number] },
    ];
    const effectiveWaypoints = [makeWaypoint({ name: 'SP', type: 'sp' })];
    const contestant = makeContestant(1, { actual_route: { waypoints: actualRouteWaypoints }, effective_waypoints: effectiveWaypoints });
    const result = getRenderedRoute(baseRoute, [], { 1: contestant }, 1, false, false);
    expect(result.waypoints.map((w) => ({ name: w.name, type: w.type, latitude: w.latitude, longitude: w.longitude }))).toEqual([
      { name: 'SP', type: 'sp', latitude: 60, longitude: 11 },
      { name: 'TRG1', type: 'ul', latitude: 60.2, longitude: 11.2 },
      { name: 'FP', type: 'fp', latitude: 60.5, longitude: 11.5 },
    ]);
    // Every field RouteRenderer's polyline/gate-line code reads must be a defined, safe
    // default - not undefined - or the same Leaflet crash resurfaces.
    result.waypoints.forEach((waypoint) => {
      expect(Number.isFinite(waypoint.latitude)).toBe(true);
      expect(Number.isFinite(waypoint.longitude)).toBe(true);
      expect(waypoint.gate_line).toEqual([]);
      expect(waypoint.gate_check).toBe(false);
      expect(waypoint.time_check).toBe(false);
    });
  });

  it('substitutes effective_waypoints when actual_route is absent', () => {
    const effectiveWaypoints = [
      makeWaypoint({ name: 'SP', type: 'sp' }),
      makeWaypoint({ name: 'TP1', type: 'tp' }),
      makeWaypoint({ name: 'TP2', type: 'tp' }),
      makeWaypoint({ name: 'FP', type: 'fp' }),
    ];
    const contestant = makeContestant(1, { effective_waypoints: effectiveWaypoints });
    const result = getRenderedRoute(baseRoute, [], { 1: contestant }, 1, false, false);
    expect(result.waypoints).toBe(effectiveWaypoints);
  });

  it('falls back to the base route when the contestant has an empty/missing declaration payload', () => {
    const contestant = makeContestant(1, {});
    const result = getRenderedRoute(baseRoute, [], { 1: contestant }, 1, false, false);
    expect(result).toBe(baseRoute);
  });

  it('falls back to the base route when the selected contestant is not in the contestants map', () => {
    const result = getRenderedRoute(baseRoute, [], {}, 999, false, false);
    expect(result).toBe(baseRoute);
  });

  it('uses the catalogue-derived visible route for an unknown-legs task with secrets hidden', () => {
    const unknownLegsRoute = makeRoute([makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'TRG1', type: 'ul' }), makeWaypoint({ name: 'FP', type: 'fp' })]);
    const targets: NavigationTaskCatalogueTarget[] = [
      { name: 'SP', coordinates: [11, 60], kind: 'catalogue_turnpoint', segment_name: 'segment_1' },
      { name: 'B', coordinates: [11.5, 60.5], kind: 'catalogue_turnpoint', segment_name: 'segment_2' },
    ];
    // navTaskDisplaySecrets=true but displaySecrets=false -> canSeeSecrets is false, so the
    // catalogue-built visible route (not the raw declared/base route) must be used.
    const result = getRenderedRoute(unknownLegsRoute, targets, {}, null, true, false);
    expect(result.name).toBe('Unknown legs visible route');
    expect(result.waypoints.map((w) => w.name)).toEqual(['SP', 'B']);
  });

  it('does NOT use the catalogue-derived route for an unknown-legs task when secrets are visible', () => {
    const unknownLegsRoute = makeRoute([makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'TRG1', type: 'ul' }), makeWaypoint({ name: 'FP', type: 'fp' })]);
    const targets: NavigationTaskCatalogueTarget[] = [{ name: 'SP', coordinates: [11, 60], kind: 'catalogue_turnpoint', segment_name: 'segment_1' }];
    const result = getRenderedRoute(unknownLegsRoute, targets, {}, null, true, true);
    expect(result).toBe(unknownLegsRoute);
  });
});

describe('buildUnknownLegRouteDataFromTargets', () => {
  it('returns null when there are no segment-tagged catalogue_turnpoint targets', () => {
    expect(buildUnknownLegRouteDataFromTargets([])).toBeNull();
    expect(buildUnknownLegRouteDataFromTargets([{ name: 'A', coordinates: [11, 60], kind: 'hidden_gate' }])).toBeNull();
  });

  it('excludes hidden-gate and hidden-stretch names, orders segments alphabetically', () => {
    const targets: NavigationTaskCatalogueTarget[] = [
      { name: 'B1', coordinates: [11.1, 60.1], kind: 'catalogue_turnpoint', segment_name: 'segment_2' },
      { name: 'A1', coordinates: [11.0, 60.0], kind: 'catalogue_turnpoint', segment_name: 'segment_1' },
      { name: 'HIDDEN', coordinates: [11.2, 60.2], kind: 'catalogue_turnpoint', segment_name: 'segment_1' },
      { name: 'HIDDEN', coordinates: [11.2, 60.2], kind: 'hidden_gate' },
    ];
    const result = buildUnknownLegRouteDataFromTargets(targets);
    expect(result).not.toBeNull();
    expect(result!.waypoints.map((w) => w.name)).toEqual(['A1', 'B1']);
  });
});

describe('getRenderedCatalogueTargets', () => {
  const baseRoute = makeRoute([makeWaypoint({ name: 'SP', type: 'sp' })]);
  const targets: NavigationTaskCatalogueTarget[] = [{ name: 'TP1', coordinates: [11, 60], kind: 'catalogue_turnpoint' }];

  const A3 = 'contract_navigation_time_controls';

  it('returns the free catalogue points with no contestant selected on a contract-navigation task (2.A3 general view)', () => {
    const result = getRenderedCatalogueTargets(targets, baseRoute, {}, null, false, false, A3);
    expect(result).toEqual(targets);
  });

  it('draws the free points of 2.A3 also when secrets may be shown, and never the secret kinds', () => {
    const mixed: NavigationTaskCatalogueTarget[] = [
      ...targets,
      { name: 'TP2', coordinates: [11.1, 60.1], kind: 'catalogue_turnpoint' },
      { name: 'HG', coordinates: [11.2, 60.2], kind: 'hidden_gate' },
      { name: 'TRG', coordinates: [11.3, 60.3], kind: 'unknown_leg_trigger' },
      { name: 'DUM', coordinates: [11.4, 60.4], kind: 'catalogue_turnpoint', trigger_point_id: 'x' },
      { name: 'C', coordinates: [11.5, 60.5], kind: 'circle_center_marker' },
      { name: 'BAD', coordinates: [NaN, 60.5], kind: 'catalogue_turnpoint' },
    ];
    for (const secrets of [false, true]) {
      const result = getRenderedCatalogueTargets(mixed, baseRoute, {}, null, secrets, secrets, A3);
      expect(result.map((t) => t.name)).toEqual(['TP1', 'TP2']);
    }
  });

  it('draws nothing for a 2.A3 task with an empty catalogue', () => {
    expect(getRenderedCatalogueTargets([], baseRoute, {}, null, false, false, A3)).toEqual([]);
  });

  it('replaces the free points by the declared route when a 2.A3 contestant with a declaration is selected', () => {
    const contestant = makeContestant(1, { effective_waypoints: [makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'FP', type: 'fp' })] });
    expect(getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false, A3)).toEqual([]);
  });

  it('shows the free points for a selected 2.A3 contestant without a declaration, without crashing', () => {
    const contestant = makeContestant(1, {});
    expect(getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false, A3)).toBe(targets);
    expect(getRenderedCatalogueTargets(targets, baseRoute, {}, 999, false, false, A3)).toBe(targets);
  });

  it('passes targets through unchanged with no contestant selected on other subtypes', () => {
    const result = getRenderedCatalogueTargets(targets, baseRoute, {}, null, false, false, 'turnpoint_hunt');
    expect(result).toBe(targets);
  });

  it('passes targets through unchanged with no contestant selected and no subtype given', () => {
    const result = getRenderedCatalogueTargets(targets, baseRoute, {}, null, false, false);
    expect(result).toBe(targets);
  });

  it('passes targets through when the contestant payload is unknown_legs_split', () => {
    const contestant = makeContestant(1, { map_rendering_mode: 'unknown_legs_split', effective_waypoints: [makeWaypoint({ name: 'X', type: 'tp' })] });
    const result = getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false);
    expect(result).toBe(targets);
  });

  it('hides the catalogue overlay when the contestant has a non-empty declared effective route', () => {
    const contestant = makeContestant(1, { effective_waypoints: [makeWaypoint({ name: 'SP', type: 'sp' }), makeWaypoint({ name: 'FP', type: 'fp' })] });
    const result = getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false);
    expect(result).toEqual([]);
  });

  it('falls back to showing the catalogue targets when the contestant has no declared effective route', () => {
    const contestant = makeContestant(1, {});
    const result = getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false);
    expect(result).toBe(targets);
  });

  it('falls back to showing the catalogue targets when actual_route is present but has no waypoints', () => {
    const contestant = makeContestant(1, {
      actual_route: { waypoints: [] },
      map_rendering_mode: 'not_unknown_legs_split',
    });
    const result = getRenderedCatalogueTargets(targets, baseRoute, { 1: contestant }, 1, false, false);
    expect(result).toBe(targets);
  });
});

describe('isAvailablePointsView', () => {
  it('is true only for 2.A3 with no contestant selected', () => {
    expect(isAvailablePointsView('contract_navigation_time_controls', null)).toBe(true);
    expect(isAvailablePointsView('contract_navigation_time_controls', 3)).toBe(false);
    expect(isAvailablePointsView('turnpoint_hunt', null)).toBe(false);
    expect(isAvailablePointsView(null, null)).toBe(false);
    expect(isAvailablePointsView(undefined, null)).toBe(false);
  });
});

describe('routeLinePoints', () => {
  it('draws a procedure turn as its turn points and any other waypoint as its position', () => {
    const turn: [number, number][] = [[60.2, 11.2], [60.3, 11.1], [60.25, 11.3], [60.2, 11.2]];
    const points = routeLinePoints([
      makeWaypoint({ name: 'SP', type: 'sp', latitude: 60, longitude: 11 }),
      makeWaypoint({ name: 'Dummy', type: 'dummy', latitude: 60.1, longitude: 11.1 }),
      makeWaypoint({ name: 'TP1', type: 'tp', latitude: 60.2, longitude: 11.2, is_procedure_turn: true, procedure_turn_points: turn }),
      makeWaypoint({ name: 'TP2', type: 'tp', latitude: 60.4, longitude: 11.4 }),
    ]);
    expect(points).toEqual([[60, 11], ...turn, [60.4, 11.4]]);
  });

  it('keeps the position of a procedure turn that has no turn points, and of an unknown leg', () => {
    const points = routeLinePoints([
      makeWaypoint({ name: 'TP1', type: 'tp', latitude: 60.2, longitude: 11.2, is_procedure_turn: true, procedure_turn_points: [] }),
      makeWaypoint({ name: 'UL', type: 'ul', latitude: 60.4, longitude: 11.4, is_procedure_turn: true, procedure_turn_points: [[1, 2]] }),
    ]);
    expect(points).toEqual([[60.2, 11.2], [60.4, 11.4]]);
  });
});

describe('a circle task (2.A7) with a pilot selected', () => {
  const route = makeRoute([]);
  const circleTargets: NavigationTaskCatalogueTarget[] = [
    { name: 'SP', coordinates: [11.19238, 60.8], kind: 'circle_start_marker' },
    { name: 'CM', coordinates: [11.22, 60.8], kind: 'circle_center_marker' },
    { name: 'X', coordinates: [11.22737, 60.8], kind: 'circle_entry_marker' },
    { name: 'WP', coordinates: [11.22, 60.81078], kind: 'circle_exit_marker' },
  ];
  const effective = ['SP', 'X', 'CM', 'WP'].map((name) =>
    makeWaypoint({ name, type: 'tp', gate_check: true, gate_line: [[60.8, 11.2], [60.81, 11.2]] }),
  );
  const contestants = { 7: makeContestant(7, { effective_waypoints: effective }) };

  it('is recognised by its task subtype, not by a circle marker on the route', () => {
    expect(isCircleTask('circle')).toBe(true);
    expect(isCircleTask('turnpoint_hunt')).toBe(false);
    expect(isCircleTask(null)).toBe(false);
  });

  it('leaves a hunt with an unused circle marker to its declared route', () => {
    const hunt: NavigationTaskCatalogueTarget[] = [{ name: 'CP1', coordinates: [11.2, 60.8], kind: 'catalogue_turnpoint' }, circleTargets[1]];
    expect(getRenderedCatalogueTargets(hunt, route, contestants, 7, false, false, 'turnpoint_hunt')).toEqual([]);
    expect(getRenderedRoute(route, hunt, contestants, 7, false, false, 'turnpoint_hunt').waypoints).toEqual(effective);
  });

  it('keeps the circle markers (the rings) instead of dropping them for the effective route', () => {
    expect(getRenderedCatalogueTargets(circleTargets, route, contestants, 7, false, false, 'circle')).toEqual(circleTargets);
  });

  it('keeps the task route, so the effective SP, X, CM, WP are not drawn as gate lines', () => {
    expect(getRenderedRoute(route, circleTargets, contestants, 7, false, false, 'circle')).toBe(route);
  });
});

describe('a turnpoint hunt (2.A6, 2.B2)', () => {
  const route = makeRoute([]);
  const B2 = 'limited_fuel_turnpoint_hunt';
  const point = (name: string, latitude: number, longitude: number) =>
    makeWaypoint({ name, type: 'tp', latitude, longitude, gate_check: true, gate_line: [[latitude, longitude - 0.01], [latitude, longitude + 0.01]] });
  // As the compiler lists them: the declared sequence first, then the points it leaves out; without a sequence the
  // compulsory points in time order, then the targets
  const cp1 = point('CP1', 60.0, 11.0);
  const cp2 = point('CP2', 60.1, 11.1);
  const cp3 = point('CP3', 60.2, 11.2);
  const tp1 = point('TP 1', 60.3, 11.3);
  const tp2 = point('TP 2', 60.4, 11.4);
  const huntPayload = (declared: string[] | undefined, effective: Waypoint[]) => ({
    compulsory_point_names: ['CP1', 'CP2', 'CP3'],
    free_target_names: ['TP 1', 'TP 2'],
    ...(declared === undefined ? {} : { declared_sequence: declared }),
    effective_waypoints: effective,
  });

  it('is recognised by its task subtype', () => {
    expect(isTurnpointHunt('turnpoint_hunt')).toBe(true);
    expect(isTurnpointHunt(B2)).toBe(true);
    expect(isTurnpointHunt('circle')).toBe(false);
    expect(isTurnpointHunt(null)).toBe(false);
  });

  it('draws no route for a pilot without a declared sequence: every point is drawn as a point, without a time', () => {
    for (const declared of [undefined, []]) {
      const contestants = { 4: makeContestant(4, huntPayload(declared, [cp1, cp2, cp3, tp1, tp2])) };
      expect(getRenderedRoute(route, [], contestants, 4, false, false, B2).waypoints).toEqual([]);
      expect(getRenderedCatalogueTargets([], route, contestants, 4, false, false, B2)).toEqual([
        { name: 'CP1', coordinates: [11.0, 60.0], kind: 'known_time_gate' },
        { name: 'CP2', coordinates: [11.1, 60.1], kind: 'known_time_gate' },
        { name: 'CP3', coordinates: [11.2, 60.2], kind: 'known_time_gate' },
        { name: 'TP 1', coordinates: [11.3, 60.3], kind: 'catalogue_turnpoint' },
        { name: 'TP 2', coordinates: [11.4, 60.4], kind: 'catalogue_turnpoint' },
      ]);
    }
  });

  it('draws the declared sequence as the route and the points it leaves out as points (2.B2)', () => {
    const contestants = { 4: makeContestant(4, huntPayload(['CP1', 'TP 2', 'CP2', 'CP3'], [cp1, tp2, cp2, cp3, tp1])) };
    expect(getRenderedRoute(route, [], contestants, 4, false, false, B2).waypoints).toEqual([cp1, tp2, cp2, cp3]);
    expect(getRenderedCatalogueTargets([], route, contestants, 4, false, false, B2)).toEqual([
      { name: 'TP 1', coordinates: [11.3, 60.3], kind: 'catalogue_turnpoint' },
    ]);
  });

  it('keeps the whole route when the sequence names every point (2.A6)', () => {
    const effective = [cp1, tp1, cp2, tp2, cp3];
    const contestants = { 4: makeContestant(4, huntPayload(['CP1', 'TP 1', 'CP2', 'TP 2', 'CP3'], effective)) };
    expect(splitHuntRouteAtDeclaredSequence(contestants[4].compiled_effective_route_payload, 'turnpoint_hunt')).toBeNull();
    expect(getRenderedRoute(route, [], contestants, 4, false, false, 'turnpoint_hunt').waypoints).toBe(effective);
    expect(getRenderedCatalogueTargets([], route, contestants, 4, false, false, 'turnpoint_hunt')).toEqual([]);
  });

  it('keeps the route of a 2.A6 pilot without a declared sequence (only 2.B2 is split)', () => {
    const effective = [cp1, cp2, cp3];
    const contestants = { 4: makeContestant(4, huntPayload(undefined, effective)) };
    expect(splitHuntRouteAtDeclaredSequence(contestants[4].compiled_effective_route_payload, 'turnpoint_hunt')).toBeNull();
    expect(getRenderedRoute(route, [], contestants, 4, false, false, 'turnpoint_hunt').waypoints).toBe(effective);
    expect(getRenderedCatalogueTargets([], route, contestants, 4, false, false, 'turnpoint_hunt')).toEqual([]);
  });

  it('leaves other tasks alone: a route without hunt targets is not split', () => {
    expect(splitHuntRouteAtDeclaredSequence({ effective_waypoints: [cp1, cp2] }, B2)).toBeNull();
    expect(splitHuntRouteAtDeclaredSequence(undefined, B2)).toBeNull();
    expect(splitHuntRouteAtDeclaredSequence(huntPayload([], [cp1, tp1]), null)).toBeNull();
  });

  it('draws the compulsory points and the targets with no pilot selected', () => {
    const targets: NavigationTaskCatalogueTarget[] = [
      { name: 'TP 1', coordinates: [11.3, 60.3], kind: 'catalogue_turnpoint' },
      { name: 'CP1', coordinates: [11.0, 60.0], kind: 'known_time_gate' },
    ];
    expect(getRenderedCatalogueTargets(targets, route, {}, null, false, false, B2)).toBe(targets);
  });
});
