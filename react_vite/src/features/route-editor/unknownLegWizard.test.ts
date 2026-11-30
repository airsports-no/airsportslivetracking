import type { RoutePoint } from '../../types';
import {
  nameUnknownLegsRoutePoints,
  previousOnDummyBranch,
} from './unknownLegWizard';

const makeRoutePoint = (overrides: Partial<RoutePoint> = {}): RoutePoint => ({
  id: 'point-1',
  name: 'WP1',
  type: 'tp' as RoutePoint['type'],
  featureType: 'route_waypoint' as NonNullable<RoutePoint['featureType']>,
  lat: 60,
  lng: 11,
  width: 1852,
  isTiming: false,
  isPassing: true,
  segmentType: 'straight' as RoutePoint['segmentType'],
  ...overrides,
});

describe('nameUnknownLegsRoutePoints', () => {
  const backbone = () => [
    makeRoutePoint({ id: 'sp', name: 'SP', type: 'sp' }),
    makeRoutePoint({ id: 'ul-a', name: 'WP 2', type: 'ul' }),
    makeRoutePoint({ id: 'secret-a', name: 'Secret 6', type: 'secret' }),
    makeRoutePoint({ id: 'tp-a', name: 'WP 3' }),
    makeRoutePoint({ id: 'ul-b', name: 'WP 4', type: 'ul' }),
    makeRoutePoint({ id: 'tp-b', name: 'WP 5' }),
    makeRoutePoint({ id: 'fp', name: 'FP', type: 'fp' }),
  ];
  const dummy = (id: string, triggerPointId: string, branchSequence: number, name: string) =>
    makeRoutePoint({ id, name, type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId, branchSequence });

  it('numbers the shown points in map order, with each trigger\'s dummies right after it', () => {
    const named = nameUnknownLegsRoutePoints(backbone(), [
      dummy('d-b1', 'ul-b', 0, 'WP 4-D1'),
      dummy('d-a2', 'ul-a', 1, 'WP 2-D2'),
      dummy('d-a1', 'ul-a', 0, 'WP 2-D1'),
    ]);

    expect(named.routePoints.map((point) => point.name)).toEqual([
      'SP',
      'Unknown leg 1',
      'Secret 6',
      'TP 3',
      'Unknown leg 2',
      'TP 5',
      'FP',
    ]);
    expect(Object.fromEntries(named.standalonePoints.map((point) => [point.id, point.name]))).toEqual({
      'd-a1': 'TP 1',
      'd-a2': 'TP 2',
      'd-b1': 'TP 4',
    });
  });

  it('keeps the trigger types and returns the same arrays when the names are already right', () => {
    const first = nameUnknownLegsRoutePoints(backbone(), [dummy('d-a1', 'ul-a', 0, 'WP 2-D1')]);
    expect(first.routePoints[1].type).toBe('ul');

    const second = nameUnknownLegsRoutePoints(first.routePoints, first.standalonePoints);
    expect(second.routePoints).toBe(first.routePoints);
    expect(second.standalonePoints).toBe(first.standalonePoints);
  });
});

describe('previousOnDummyBranch', () => {
  const trigger = makeRoutePoint({ id: 'ul-1', name: 'UL1', type: 'ul' as RoutePoint['type'] });
  const dummy = (id: string, branchSequence: number) => makeRoutePoint({
    id,
    type: 'dummy' as RoutePoint['type'],
    featureType: 'dummy_branch_waypoint',
    triggerPointId: 'ul-1',
    branchSequence,
  });

  it('starts the first dummy leg at the trigger and later ones at the previous branch point', () => {
    const first = dummy('d-1', 0);
    const second = dummy('d-2', 1);
    const routePoints = [makeRoutePoint({ id: 'sp' }), trigger];
    const standalonePoints = [second, first];
    expect(previousOnDummyBranch(first, routePoints, standalonePoints)?.id).toBe('ul-1');
    expect(previousOnDummyBranch(second, routePoints, standalonePoints)?.id).toBe('d-1');
  });

  it('has nothing for a point that is not on a dummy branch', () => {
    expect(previousOnDummyBranch(trigger, [trigger], [])).toBeUndefined();
  });
});
