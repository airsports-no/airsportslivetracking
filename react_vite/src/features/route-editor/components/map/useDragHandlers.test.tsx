// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import L from 'leaflet';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ObservationMarker, RoutePoint } from '../../../../types';
import useDragHandlers from './useDragHandlers';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const point = (id: string, lat: number, lng: number, extra: Partial<RoutePoint> = {}): RoutePoint => ({
  id, name: id, lat, lng, type: 'tp', width: 1852, isTiming: true, isPassing: true, segmentType: 'straight', ...extra,
} as RoutePoint);

type Handlers = ReturnType<typeof useDragHandlers>;

const mount = (props: { maxObsDist: number; observationMarkers?: ObservationMarker[]; markers?: { [key: string]: L.Layer } }) => {
  const container = document.createElement('div');
  const root: Root = createRoot(container);
  const setRoutePoints = vi.fn();
  const setStandalonePoints = vi.fn();
  const routeLine = { setLatLngs: vi.fn() };
  const markersRef = { current: props.markers ?? {} };
  const latest: { handlers: Handlers | null } = { handlers: null };
  const Probe = ({ maxObsDist }: { maxObsDist: number }) => {
    latest.handlers = useDragHandlers({
      mapRef: { current: null },
      setRoutePoints,
      setStandalonePoints,
      setPolygons: vi.fn(),
      observationMarkers: props.observationMarkers ?? [],
      markersRef,
      routeLineRef: { current: routeLine as unknown as L.Polyline },
      setSelectedId: vi.fn(),
      setSelectionType: vi.fn(),
      setMode: vi.fn(),
      maxObsDist,
    });
    return null;
  };
  act(() => root.render(<Probe maxObsDist={props.maxObsDist} />));
  return {
    handlers: () => latest.handlers as Handlers,
    rerender: (maxObsDist: number) => act(() => root.render(<Probe maxObsDist={maxObsDist} />)),
    setRoutePoints, setStandalonePoints, routeLine, markersRef, unmount: () => act(() => root.unmount()),
  };
};

const mountWithPolygons = (setPolygons: any) => {
  const container = document.createElement('div');
  const root: Root = createRoot(container);
  const markersRef = { current: {} as { [key: string]: L.Layer } };
  const latest: { handlers: Handlers | null } = { handlers: null };
  const Probe = () => {
    latest.handlers = useDragHandlers({
      mapRef: { current: null }, setRoutePoints: vi.fn(), setStandalonePoints: vi.fn(), setPolygons,
      observationMarkers: [], markersRef, routeLineRef: { current: null }, setSelectedId: vi.fn(), setSelectionType: vi.fn(),
      setMode: vi.fn(), maxObsDist: 926,
    });
    return null;
  };
  act(() => root.render(<Probe />));
  return { handlers: () => latest.handlers as Handlers, markersRef, unmount: () => act(() => root.unmount()) };
};

const mouse = (lat: number, lng: number) => ({ latlng: L.latLng(lat, lng) }) as unknown as L.LeafletMouseEvent;
const applyTo = (setter: ReturnType<typeof vi.fn>, previous: RoutePoint[]): RoutePoint[] => setter.mock.calls[0][0](previous);

describe('dragging a point that was pressed off its centre', () => {
  let unmount: (() => void) | null = null;
  afterEach(() => { unmount?.(); unmount = null; });

  // 0.0001 degrees of latitude are about 11 m: the press is off the centre, and the pointer then moves past the 5 m that makes it a drag
  const pressOffset = 0.0001;
  const moveBy = 0.0002;
  const start = (points: RoutePoint[], selectionType = 'point') => {
    const view = mount({ maxObsDist: 926 });
    unmount = view.unmount;
    const pressed = L.latLng(60 + pressOffset, 11);
    view.handlers().dragRef.current = { type: 'point', id: 'b', index: 1, startLatLng: pressed, initialPoints: points, hasMoved: false, selectionType };
    return view;
  };
  const points = [point('a', 59.9, 10.9), point('b', 60, 11, { segmentType: 'curved', controlLat: 59.95, controlLng: 10.9 }), point('c', 60.1, 11.1, { segmentType: 'curved', controlLat: 60.05, controlLng: 11.1 })];

  it('moves the point and its curve controls by the same displacement on drop, and the point does not jump to the pointer', () => {
    const view = start(points);
    view.handlers().handleDragMove(mouse(60 + pressOffset + moveBy, 11));
    expect(view.setRoutePoints).not.toHaveBeenCalled();
    view.handlers().handleDragEnd(mouse(60 + pressOffset + moveBy, 11));
    const moved = applyTo(view.setRoutePoints, points);
    expect(moved[1].lat).toBeCloseTo(60 + moveBy, 9);
    expect(moved[1].lng).toBeCloseTo(11, 9);
    expect(moved[1].controlLat).toBeCloseTo(59.95 + moveBy, 9);
    expect(moved[2].controlLat).toBeCloseTo(60.05 + moveBy, 9);
    // The point and the controls moved the same amount: the curve is not bent
    expect(moved[1].lat - 60).toBeCloseTo(moved[1].controlLat! - 59.95, 9);
  });

  it('moves a standalone point and its curve controls by the same displacement on drop', () => {
    const standalone = [point('x', 59, 10), point('b', 60, 11, { segmentType: 'curved', controlLat: 59.95, controlLng: 10.9 })];
    const view = start(standalone, 'standalone_point');
    view.handlers().dragRef.current.index = 1;
    view.handlers().handleDragMove(mouse(60 + pressOffset + moveBy, 11));
    view.handlers().handleDragEnd(mouse(60 + pressOffset + moveBy, 11));
    const moved = applyTo(view.setStandalonePoints, standalone);
    expect(moved[1].lat).toBeCloseTo(60 + moveBy, 9);
    expect(moved[1].controlLat).toBeCloseTo(59.95 + moveBy, 9);
  });

  it('draws the preview with the point and its controls moved by the pointer movement, not at the pointer', () => {
    const view = start(points);
    const group = new L.FeatureGroup();
    const mark = L.circleMarker([60, 11]);
    group.addLayer(mark);
    view.markersRef.current['point-b'] = group;
    view.handlers().handleDragMove(mouse(60 + pressOffset + 0.001, 11));
    expect(mark.getLatLng().lat).toBeCloseTo(60.001, 9);
    expect(view.routeLine.setLatLngs).toHaveBeenCalled();
  });
});

describe('dragging a curve handle or a zone corner that was pressed off its centre', () => {
  let unmount: (() => void) | null = null;
  afterEach(() => { unmount?.(); unmount = null; });
  const route = [point('a', 59.9, 10.9), point('b', 60, 11, { segmentType: 'curved', controlLat: 59.95, controlLng: 10.9 })];
  const pressed = L.latLng(60.0001, 11);
  const to = mouse(60.0003, 11.0002);

  it('moves a curve handle by the pointer movement on drop', () => {
    const view = mount({ maxObsDist: 926 });
    unmount = view.unmount;
    view.handlers().dragRef.current = { type: 'curve_control', id: 'b', index: 1, startLatLng: pressed, initialPoints: route, hasMoved: false, selectionType: 'point', previous: route[0] };
    view.handlers().handleDragMove(to);
    view.handlers().handleDragEnd(to);
    const moved = applyTo(view.setRoutePoints, route);
    expect(moved[1].controlLat).toBeCloseTo(59.95 + 0.0002, 9);
    expect(moved[1].controlLng).toBeCloseTo(10.9 + 0.0002, 9);
  });

  it('draws the curve handle moved by the pointer movement, not at the pointer', () => {
    const view = mount({ maxObsDist: 926 });
    unmount = view.unmount;
    const handle = L.circleMarker([59.95, 10.9]);
    view.markersRef.current['curve-handle-b'] = handle;
    view.handlers().dragRef.current = { type: 'curve_control', id: 'b', index: 1, startLatLng: pressed, initialPoints: route, hasMoved: false, selectionType: 'point', previous: route[0] };
    view.handlers().handleDragMove(to);
    expect(handle.getLatLng().lat).toBeCloseTo(59.9502, 9);
    expect(handle.getLatLng().lng).toBeCloseTo(10.9002, 9);
  });

  const corners = [{ lat: 60, lng: 11 }, { lat: 60, lng: 11.1 }, { lat: 60.1, lng: 11.1 }] as unknown as RoutePoint[];
  const startCorner = (view: { handlers: () => Handlers }) => {
    view.handlers().dragRef.current = { type: 'poly_vertex', polyId: 'z', vertexIndex: 0, startLatLng: pressed, initialPoints: corners, hasMoved: false };
  };

  it('moves a zone corner by the pointer movement on drop', () => {
    const setPolygons = vi.fn();
    const view = mountWithPolygons(setPolygons);
    unmount = view.unmount;
    startCorner(view);
    view.handlers().handleDragMove(to);
    view.handlers().handleDragEnd(to);
    const result = setPolygons.mock.calls[0][0]([{ id: 'z', points: corners }]);
    expect(result[0].points[0].lat).toBeCloseTo(60.0002, 9);
    expect(result[0].points[0].lng).toBeCloseTo(11.0002, 9);
    expect(result[0].points[1]).toEqual(corners[1]);
  });

  it('draws a zone corner moved by the pointer movement, and does not move it on a press without movement', () => {
    const view = mountWithPolygons(vi.fn());
    unmount = view.unmount;
    const handle = L.circleMarker([60, 11]);
    view.markersRef.current['poly-handle-z-0'] = handle;
    startCorner(view);
    view.handlers().handleDragMove(mouse(60.0001, 11));
    expect(handle.getLatLng().lat).toBe(60);
    view.handlers().handleDragMove(to);
    expect(handle.getLatLng().lat).toBeCloseTo(60.0002, 9);
  });
});

describe('a click forwarded from a hit area to the map', () => {
  it('is handled once, also by a handler that selects by hit like the editor does', async () => {
    const { default: LeafletLib } = await import('leaflet');
    const { createHitRegistry, drawPoints } = await import('./renderers');
    const container = document.createElement('div');
    document.body.appendChild(container);
    const map = LeafletLib.map(container).setView([60, 11], 10);
    const hits = createHitRegistry(map, 'add_observation');
    const markersRef = { current: {} as { [key: string]: L.Layer } };
    drawPoints(map, [point('a', 60, 11)], 'add_observation', null, markersRef, { current: null }, () => {}, () => {}, true, () => {}, () => {}, () => {}, 'point', { hits });
    const placed = vi.fn();
    map.on('click', placed);
    let area: L.CircleMarker | null = null;
    (markersRef.current['point-a'] as L.FeatureGroup).eachLayer((layer) => {
      if ((layer as any).options?.className === 'route-hit') area = layer as L.CircleMarker;
    });
    (area as unknown as L.CircleMarker).getElement()!.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 0, clientY: 0 }));
    expect(placed).toHaveBeenCalledTimes(1);
  });
});

describe('the preview of what a drag removes', () => {
  it('fades by the current maximum distance of the photos, also in callbacks made before it was changed', () => {
    const photo: ObservationMarker = { id: 'p', name: 'Obs 1', lat: 60.0005, lng: 11.05 } as ObservationMarker;
    const photoMark = { options: { interactive: false, opacity: 1, fillOpacity: 0.8 }, setStyle: vi.fn(), getTooltip: () => null };
    const route = [point('a', 60, 11, { type: 'sp' }), point('b', 60, 11.1, { type: 'fp' })];
    const view = mount({ maxObsDist: 10, observationMarkers: [photo], markers: { 'obs-p': photoMark as unknown as L.Layer } });
    // The callbacks as the map layers captured them, before the limit was changed
    const captured = view.handlers();
    view.rerender(926);
    captured.dragRef.current = { type: 'point', id: 'b', index: 1, startLatLng: L.latLng(60, 11.1), initialPoints: route, hasMoved: true, selectionType: 'point' };
    // b moves far north: the photo, 55 m from the route before, is much farther away after
    captured.handleDragMove(mouse(60.1, 11.1));
    expect(photoMark.setStyle).toHaveBeenCalled();
    view.unmount();
  });
});
