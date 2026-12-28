// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import L from 'leaflet';
import type { NavigationTaskCatalogueTarget, ProhibitedZone, Waypoint } from '../../types';
import { fitWhenSized, isFittable, taskBounds } from './taskBounds';

const waypoint = (latitude: number, longitude: number, gate_line: [number, number][] = []) =>
  ({ name: 'P', latitude, longitude, gate_line } as unknown as Waypoint);

const route = (over: Partial<{ waypoints: Waypoint[]; takeoff_gates: Waypoint[]; landing_gates: Waypoint[]; prohibited_set: ProhibitedZone[] }> = {}) => ({
  waypoints: [],
  takeoff_gates: [],
  landing_gates: [],
  prohibited_set: [],
  ...over,
});

// The 2.B3 tutorial's landing area at Hamar Stafsberg, [lng, lat] as the API sends zone paths
const landingArea: ProhibitedZone = {
  id: 1,
  name: 'Zone 1',
  type: 'duration_landing_area',
  path: [[11.06444, 60.82366], [11.07431, 60.81523], [11.06984, 60.81398], [11.05998, 60.8224]],
};

describe('taskBounds', () => {
  it('is the waypoints when the task has a route, leaving out zones elsewhere', () => {
    const bounds = taskBounds(route({
      waypoints: [waypoint(60, 10), waypoint(61, 11)],
      prohibited_set: [{ ...landingArea, path: [[20, 70], [21, 70], [21, 71]] }],
    }));
    expect(bounds.getSouth()).toBe(60);
    expect(bounds.getNorth()).toBe(61);
    expect(bounds.getEast()).toBe(11);
  });

  it('fits a 2.B3 duration task on its landing area and take-off/landing gates', () => {
    const bounds = taskBounds(route({
      prohibited_set: [landingArea],
      takeoff_gates: [waypoint(60.82065, 11.065, [[60.82111, 11.06667], [60.82019, 11.06332]])],
      landing_gates: [waypoint(60.817, 11.069, [[60.81744, 11.07096], [60.81652, 11.06761]])],
    }));
    expect(isFittable(bounds)).toBe(true);
    expect(bounds.getSouth()).toBeCloseTo(60.81398);
    expect(bounds.getNorth()).toBeCloseTo(60.82366);
    expect(bounds.getWest()).toBeCloseTo(11.05998);
    expect(bounds.getEast()).toBeCloseTo(11.07431);
  });

  it('uses a gate without a gate line by its position', () => {
    const bounds = taskBounds(route({ takeoff_gates: [waypoint(59, 9)], landing_gates: [waypoint(59.5, 9.5)] }));
    expect(bounds.getSouth()).toBe(59);
    expect(bounds.getNorth()).toBe(59.5);
  });

  it('fits catalogue targets of a hunt without a route, the circle with its outer radius', () => {
    const targets: NavigationTaskCatalogueTarget[] = [
      { name: 'TP 1', coordinates: [10, 60], kind: 'catalogue_turnpoint' },
      { name: 'TP 2', coordinates: [10.2, 60.1], kind: 'catalogue_turnpoint' },
    ];
    const bounds = taskBounds(route(), targets);
    expect(bounds.getWest()).toBe(10);
    expect(bounds.getEast()).toBe(10.2);

    const circle = taskBounds(route(), [{ name: 'C', coordinates: [10, 60], kind: 'circle_center_marker' }], 1000);
    // 1000 m is about 0.009 degrees of latitude
    expect(circle.getNorth() - circle.getSouth()).toBeCloseTo(0.018, 3);
  });

  it('leaves out coordinates that are not finite and is not fittable with nothing to show', () => {
    const bad = taskBounds(route(), [{ name: 'X', coordinates: [Number.NaN, 60] }]);
    expect(isFittable(bad)).toBe(false);
    expect(isFittable(taskBounds(route()))).toBe(false);
    expect(isFittable(taskBounds(null))).toBe(false);
  });
});

// A stand-in for the Leaflet map: its size, its resize listeners and the fits made
function fakeMap(width: number, height: number) {
  const listeners = new Set<() => void>();
  const size = { x: width, y: height };
  return {
    size,
    listeners,
    fitBounds: vi.fn(),
    getSize: () => size,
    on: (_event: string, listener: () => void) => listeners.add(listener),
    off: (_event: string, listener: () => void) => listeners.delete(listener),
    resize(x: number, y: number) {
      size.x = x;
      size.y = y;
      [...listeners].forEach((listener) => listener());
    },
  };
}

describe('fitWhenSized', () => {
  const bounds = L.latLngBounds([[60, 10], [61, 11]]);

  it('fits at once and reports it when the map has a size', () => {
    const map = fakeMap(800, 600);
    const onFitted = vi.fn();
    expect(fitWhenSized(map as unknown as L.Map, bounds, onFitted)).toBeNull();
    expect(map.fitBounds).toHaveBeenCalledTimes(1);
    expect(onFitted).toHaveBeenCalledTimes(1);
  });

  it('reports nothing while the map is 0x0, then fits and reports once it is laid out', () => {
    const map = fakeMap(0, 0);
    const onFitted = vi.fn();
    const cancel = fitWhenSized(map as unknown as L.Map, bounds, onFitted);
    expect(cancel).not.toBeNull();
    expect(map.fitBounds).not.toHaveBeenCalled();
    // Reporting the fit here would end the initial load and drop the waiting fit
    expect(onFitted).not.toHaveBeenCalled();
    map.resize(0, 300);
    expect(onFitted).not.toHaveBeenCalled();
    map.resize(800, 600);
    expect(map.fitBounds).toHaveBeenCalledTimes(1);
    expect(onFitted).toHaveBeenCalledTimes(1);
    expect(map.listeners.size).toBe(0);
  });

  it('stops waiting when cancelled', () => {
    const map = fakeMap(0, 0);
    const onFitted = vi.fn();
    fitWhenSized(map as unknown as L.Map, bounds, onFitted)!();
    map.resize(800, 600);
    expect(map.fitBounds).not.toHaveBeenCalled();
    expect(onFitted).not.toHaveBeenCalled();
  });
});
