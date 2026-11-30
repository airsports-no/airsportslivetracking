import { describe, expect, it } from 'vitest';
import type { RoutePoint } from '../../types';
import { routeRuns } from './routeRuns';

const point = (id: string, extra: Partial<RoutePoint> = {}): RoutePoint => ({
  id, name: id, lat: 60, lng: 10, type: 'tp', featureType: 'route_waypoint', segmentType: 'straight', width: 1852, isTiming: true, isPassing: true, ...extra,
});
const ids = (runs: { from: RoutePoint; to: RoutePoint }[][]) => runs.map((run) => run.map((leg) => `${leg.from.id}>${leg.to.id}`));

describe('what the editor draws', () => {
  it('draws an ordinary route as one run', () => {
    const route = [point('SP', { type: 'sp' }), point('A'), point('FP', { type: 'fp' })];
    expect(ids(routeRuns(route, []).segments)).toEqual([['SP>A', 'A>FP']]);
    expect(routeRuns(route, []).unknownLegs).toEqual([]);
  });

  it('draws no leg between two segments that are not connected', () => {
    const route = [point('SP', { type: 'sp' }), point('A'), point('C', { startsNewSegment: true }), point('FP', { type: 'fp' })];
    expect(ids(routeRuns(route, []).segments)).toEqual([['SP>A'], ['C>FP']]);
  });

  it('draws the unknown legs apart from the segments, and the extension as part of its segment', () => {
    const extension = point('E1', { type: 'dummy', featureType: 'dummy_branch_waypoint', triggerPointId: 'P', branchSequence: 0 });
    const route = [
      point('SP', { type: 'sp' }), point('P', { type: 'ul' }), point('X', { type: 'ul' }), point('G', { type: 'secret' }), point('C'), point('FP', { type: 'fp' }),
    ];
    const runs = routeRuns(route, [extension]);
    expect(ids(runs.segments)).toEqual([['SP>P'], ['C>FP']]);
    expect(ids(runs.unknownLegs)).toEqual([['P>X', 'X>G', 'G>C']]);
    expect(ids(runs.extensions)).toEqual([['P>E1']]);
  });
});
