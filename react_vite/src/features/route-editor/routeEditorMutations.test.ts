import {
  updateItemById,
  convertPointType,
  reorderItemsById,
  deleteItemById,
  normalizeDeletedBackboneRoutePoints,
  renumberRoutePoints,
  reverseRoutePoints,
  hasConnectedSegments,
  setWidthOfPoints,
  nauticalMilesToMetres,
  metresToNauticalMiles,
  secretGateChecks,
  timedHiddenGateWarnings,
} from './routeEditorMutations';
import type { RoutePoint } from '../../types';
import { planRouteChange } from './routeIntegrity';

function makePoint(overrides: Partial<RoutePoint> & { id: string; type: RoutePoint['type'] }): RoutePoint {
  return {
    name: overrides.type.toUpperCase(),
    lat: 60,
    lng: 11,
    segmentType: 'straight',
    width: 100,
    isTiming: false,
    isPassing: true,
    featureType: 'route_waypoint',
    ...overrides,
  };
}

describe('updateItemById', () => {
  it('applies the updater only to the matching item', () => {
    const items = [{ id: 'a', value: 1 }, { id: 'b', value: 2 }];
    const result = updateItemById(items, 'b', (item) => ({ ...item, value: 99 }));
    expect(result).toEqual([{ id: 'a', value: 1 }, { id: 'b', value: 99 }]);
  });

  it('leaves the array unchanged when no item matches', () => {
    const items = [{ id: 'a', value: 1 }];
    const result = updateItemById(items, 'missing', (item) => ({ ...item, value: 99 }));
    expect(result).toEqual(items);
  });
});

describe('reorderItemsById', () => {
  const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];

  it('swaps with the previous item when moving up', () => {
    expect(reorderItemsById(items, 'b', 'up')).toEqual([{ id: 'b' }, { id: 'a' }, { id: 'c' }]);
  });

  it('is a no-op when moving the first item up', () => {
    expect(reorderItemsById(items, 'a', 'up')).toEqual(items);
  });

  it('swaps with the next item when moving down', () => {
    expect(reorderItemsById(items, 'b', 'down')).toEqual([{ id: 'a' }, { id: 'c' }, { id: 'b' }]);
  });

  it('is a no-op when moving the last item down', () => {
    expect(reorderItemsById(items, 'c', 'down')).toEqual(items);
  });

  it('returns the original array when the id is not found', () => {
    expect(reorderItemsById(items, 'missing', 'up')).toBe(items);
  });
});

describe('deleteItemById', () => {
  it('removes the matching item', () => {
    const items = [{ id: 'a' }, { id: 'b' }];
    expect(deleteItemById(items, 'a')).toEqual([{ id: 'b' }]);
  });

  it('leaves the array unchanged (by value) when the id is not found', () => {
    const items = [{ id: 'a' }];
    expect(deleteItemById(items, 'missing')).toEqual(items);
  });
});

describe('normalizeDeletedBackboneRoutePoints', () => {
  it('returns an empty array unchanged', () => {
    expect(normalizeDeletedBackboneRoutePoints([])).toEqual([]);
  });

  it('forces the first point to SP and the last to FP, leaving the middle alone', () => {
    const points = [makePoint({ id: '1', type: 'tp', name: 'WP 1' }), makePoint({ id: '2', type: 'tp', name: 'WP 2' }), makePoint({ id: '3', type: 'tp', name: 'WP 3' })];
    const result = normalizeDeletedBackboneRoutePoints(points);
    expect(result[0]).toMatchObject({ id: '1', type: 'sp', name: 'SP', featureType: 'route_waypoint' });
    expect(result[1]).toMatchObject({ id: '2', type: 'tp', name: 'WP 2' });
    expect(result[2]).toMatchObject({ id: '3', type: 'fp', name: 'FP', featureType: 'route_waypoint' });
  });
});

describe('renumberRoutePoints', () => {
  it('numbers SP, waypoints, and FP in order for a non-three-point-backbone task', () => {
    const points = [
      makePoint({ id: '1', type: 'sp' }),
      makePoint({ id: '2', type: 'tp' }),
      makePoint({ id: '3', type: 'tp' }),
      makePoint({ id: '4', type: 'fp' }),
    ];
    const result = renumberRoutePoints(points, false);
    expect(result.map((p) => p.name)).toEqual(['SP', 'WP 1', 'WP 2', 'FP']);
    expect(result.map((p) => p.type)).toEqual(['sp', 'tp', 'tp', 'fp']);
  });

  it('keeps index 1 as MP for a three-point-backbone task', () => {
    const points = [makePoint({ id: '1', type: 'sp' }), makePoint({ id: '2', type: 'tp' }), makePoint({ id: '3', type: 'fp' })];
    const result = renumberRoutePoints(points, true);
    expect(result.map((p) => p.name)).toEqual(['SP', 'MP', 'FP']);
  });

  it('numbers secret points with a per-leg counter that resets after each real waypoint', () => {
    const points = [
      makePoint({ id: '1', type: 'sp' }),
      makePoint({ id: '2', type: 'secret' }),
      makePoint({ id: '3', type: 'secret' }),
      makePoint({ id: '4', type: 'tp' }),
      makePoint({ id: '5', type: 'secret' }),
      makePoint({ id: '6', type: 'fp' }),
    ];
    const result = renumberRoutePoints(points, false);
    expect(result.map((p) => p.name)).toEqual(['SP', 'Secret 0.1', 'Secret 0.2', 'WP 1', 'Secret 1.1', 'FP']);
  });

  it('does not overwrite the type of non-route_waypoint (CIMA marker) points to tp', () => {
    const points = [
      makePoint({ id: '1', type: 'sp' }),
      makePoint({ id: '2', type: 'circle_center', featureType: 'circle_center_marker' }),
      makePoint({ id: '3', type: 'fp' }),
    ];
    const result = renumberRoutePoints(points, false);
    // Middle point keeps its CIMA marker type - only its display name changes.
    expect(result[1].type).toBe('circle_center');
    expect(result[1].name).toBe('WP 1');
  });
});

describe('reverseRoutePoints', () => {
  it('returns the input unchanged for fewer than two points', () => {
    const points = [makePoint({ id: '1', type: 'sp' })];
    expect(reverseRoutePoints(points, false)).toBe(points);
  });

  it('reverses point order and re-derives SP/FP/segment info', () => {
    const points = [
      makePoint({ id: '1', type: 'sp', lat: 60, lng: 11, segmentType: 'straight' }),
      makePoint({ id: '2', type: 'tp', lat: 60.1, lng: 11.1, segmentType: 'curved', controlLat: 60.05, controlLng: 11.05 }),
      makePoint({ id: '3', type: 'fp', lat: 60.2, lng: 11.2, segmentType: 'straight' }),
    ];
    const result = reverseRoutePoints(points, false);
    // Original order 1,2,3 -> reversed 3,2,1; ids track the point, names/types re-derived by renumberRoutePoints.
    expect(result.map((p) => p.id)).toEqual(['3', '2', '1']);
    expect(result.map((p) => p.name)).toEqual(['SP', 'WP 1', 'FP']);
    expect(result.map((p) => p.type)).toEqual(['sp', 'tp', 'fp']);
    // First point after reversal is always a fresh SP: straight, no control points.
    expect(result[0].segmentType).toBe('straight');
    expect(result[0].controlLat).toBeUndefined();
    // Segment info describes the leg ARRIVING at each point. Point 3's
    // (straight) incoming-leg info becomes point 2's incoming-leg info in
    // the reversed order (index 1); the curve that used to describe the
    // physical leg between points 1 and 2 (originally point 2's incoming
    // segment) now describes that same physical leg's arrival at point 1,
    // which is at the end of the reversed order (index 2, now FP).
    expect(result[1].segmentType).toBe('straight');
    expect(result[2].segmentType).toBe('curved');
    expect(result[2].controlLat).toBe(60.05);
  });

  it('keeps index 1 as MP after reversing a three-point-backbone task', () => {
    const points = [makePoint({ id: '1', type: 'sp' }), makePoint({ id: '2', type: 'tp' }), makePoint({ id: '3', type: 'fp' })];
    const result = reverseRoutePoints(points, true);
    expect(result.map((p) => p.name)).toEqual(['SP', 'MP', 'FP']);
  });

  it('moves the start-of-segment mark to the other side of the break', () => {
    const points = [
      makePoint({ id: 'A', type: 'sp' }),
      makePoint({ id: 'B', type: 'tp' }),
      makePoint({ id: 'C', type: 'tp', startsNewSegment: true }),
      makePoint({ id: 'D', type: 'fp' }),
    ];
    const result = reverseRoutePoints(points, false);
    expect(result.map((p) => p.id)).toEqual(['D', 'C', 'B', 'A']);
    expect(result.map((p) => !!p.startsNewSegment)).toEqual([false, false, true, false]);
  });

  it('gives a point that starts a segment no leg into it after reversing', () => {
    const points = [
      makePoint({ id: 'A', type: 'sp' }),
      makePoint({ id: 'B', type: 'tp' }),
      makePoint({ id: 'C', type: 'tp', startsNewSegment: true }),
      makePoint({ id: 'D', type: 'fp', segmentType: 'curved', controlLat: 60.1, controlLng: 11.1 }),
    ];
    const result = reverseRoutePoints(points, false);
    // B starts the segment B-A now; the curve into D (originally C-D) arrives at C
    expect(result[2].segmentType).toBe('straight');
    expect(result[2].controlLat).toBeUndefined();
    expect(result[1].segmentType).toBe('curved');
  });

  it('refuses to reverse a route whose segments are connected by unknown legs', () => {
    const points = [
      makePoint({ id: 'A', type: 'sp' }),
      makePoint({ id: 'P', type: 'ul' }),
      makePoint({ id: 'C', type: 'tp' }),
      makePoint({ id: 'D', type: 'fp' }),
    ];
    expect(hasConnectedSegments(points)).toBe(true);
    expect(reverseRoutePoints(points, false)).toBe(points);
  });

});

describe('secret gate checks', () => {
  it('are checked, and timed unless the hidden gates of the task are not time gates', () => {
    expect(secretGateChecks()).toEqual({ isTiming: true, isPassing: true });
    expect(secretGateChecks(false)).toEqual({ isTiming: false, isPassing: true });
  });
});

describe('timed hidden gate warnings', () => {
  const note = 'Hidden gates are not time gates in this task.';
  const points = [
    makePoint({ id: 'sp', type: 'sp', isTiming: true }),
    makePoint({ id: 's1', type: 'secret', name: 'Secret 1', isTiming: true }),
    makePoint({ id: 's2', type: 'secret', name: 'Secret 2', isTiming: false }),
    makePoint({ id: 'tp', type: 'tp', isTiming: true }),
    makePoint({ id: 's3', type: 'secret', name: 'Secret 3', isTiming: true }),
  ];

  it('name the timed hidden gates and say what it means in the task', () => {
    expect(timedHiddenGateWarnings(points, note)).toEqual([
      `Timing Check is on for the hidden gates "Secret 1", "Secret 3". ${note}`,
    ]);
    expect(timedHiddenGateWarnings(points.slice(0, 4), note)).toEqual([
      `Timing Check is on for the hidden gate "Secret 1". ${note}`,
    ]);
  });

  it('are none where the hidden gates are timed (no note) or no hidden gate is timed', () => {
    expect(timedHiddenGateWarnings(points, null)).toEqual([]);
    expect(timedHiddenGateWarnings(points.slice(2, 4), note)).toEqual([]);
  });
});

describe('setWidthOfPoints', () => {
  const points = [
    makePoint({ id: 'sp', type: 'sp', width: 926 }),
    makePoint({ id: 'tp', type: 'tp', width: 926 }),
    makePoint({ id: 'secret', type: 'secret', width: 1000 }),
    makePoint({ id: 'fp', type: 'fp', width: 926 }),
  ];

  it('gives the chosen points the width and leaves the others and their other fields alone', () => {
    const result = setWidthOfPoints(points, new Set(['tp', 'secret']), 1852);
    expect(result.map((point) => point.width)).toEqual([926, 1852, 1852, 926]);
    expect(result[1]).toEqual({ ...points[1], width: 1852 });
    expect(result[0]).toBe(points[0]);
  });

  it('does nothing for no points, and does not change the list it was given', () => {
    expect(setWidthOfPoints(points, new Set(), 1852)).toEqual(points);
    setWidthOfPoints(points, new Set(['tp']), 1);
    expect(points[1].width).toBe(926);
  });
});

describe('gate widths in nautical miles', () => {
  it('are kept in whole metres and read back in nautical miles', () => {
    expect(nauticalMilesToMetres(0.5)).toBe(926);
    expect(nauticalMilesToMetres(0.01)).toBe(19);
    expect(metresToNauticalMiles(1852)).toBe(1);
    expect(metresToNauticalMiles(926)).toBe(0.5);
  });
});

describe('convertPointType', () => {
  const route = () => [
    makePoint({ id: 'A', type: 'sp', lat: 60, lng: 11 }),
    makePoint({ id: 'G1', type: 'secret', lat: 60, lng: 11.05 }),
    makePoint({ id: 'G2', type: 'secret', lat: 60, lng: 11.1 }),
    makePoint({ id: 'C', type: 'fp', lat: 60, lng: 11.2 }),
  ];

  it('changes the type and defaults the feature type', () => {
    const converted = convertPointType(route(), 'G1', 'ul', undefined);
    expect(converted[1]).toMatchObject({ id: 'G1', type: 'ul', featureType: 'route_waypoint' });
  });

  it('removes the hidden gates on the legs a converted hidden gate now ends, through the integrity plan', () => {
    const before = route();
    const plan = planRouteChange(before, (points) => convertPointType(points, 'G1', 'ul', undefined), [], 926);
    expect(plan.removal.hiddenGates.map((gate) => gate.id)).toEqual(['G2']);
    expect(plan.points.map((point) => point.id)).toEqual(['A', 'G1', 'C']);
  });

  it('removes nothing when the converted point was the only hidden gate on its leg', () => {
    const before = route().filter((point) => point.id !== 'G2');
    const plan = planRouteChange(before, (points) => convertPointType(points, 'G1', 'ul', undefined), [], 926);
    expect(plan.removal.hiddenGates).toEqual([]);
  });
});
