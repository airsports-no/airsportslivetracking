// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import type { RoutePoint } from '../../../types';
import RouteListView from './RouteListView';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const point = (id: string, lat: number, lng: number, type: RoutePoint['type']): RoutePoint => ({
  id, name: id, lat, lng, type, featureType: 'route_waypoint', segmentType: 'straight', width: 1852, isTiming: true, isPassing: true,
});

describe('the grouped point list', () => {
  it('lists the unknown-leg points of an unfinished route that no segment follows', () => {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    const routePoints = [point('SP', 60, 10, 'sp'), point('A', 60, 10.1, 'tp'), point('UL1', 60, 10.15, 'ul'), point('UL2', 60.05, 10.2, 'ul')];
    act(() => {
      root.render(
        <RouteListView
          routePoints={routePoints}
          standalonePoints={[]}
          gates={[]}
          observationMarkers={[]}
          polygons={[]}
          validationErrors={[]}
          groupBySegment
          onSelect={vi.fn()}
        />,
      );
    });
    expect(container.textContent).toContain('UL1');
    expect(container.textContent).toContain('UL2');
    act(() => root.unmount());
  });
});
