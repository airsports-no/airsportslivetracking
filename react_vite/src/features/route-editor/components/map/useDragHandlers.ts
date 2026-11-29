import { useRef } from 'react';
import { hasControl } from '../../curveControl';
import L from 'leaflet';
import { getQuadraticBezierPoints } from '../../../../utils/bezierPoints';
import { RoutePoint, Polygon, ObservationMarker, SelectionType, Mode } from '../../../../types';
import { selectPointByClick } from '../../pointSelection';
import { nextOnDummyBranch } from '../../unknownLegWizard';
import { greatCircleLatLngs } from './renderers';
import { routeRuns } from '../../routeRuns';
import { createDragPreview, type DragPreview } from './dragPreview';

interface useDragHandlersProps {
    mapRef: React.MutableRefObject<L.Map | null>;
    setRoutePoints: React.Dispatch<React.SetStateAction<RoutePoint[]>>;
    setStandalonePoints: React.Dispatch<React.SetStateAction<RoutePoint[]>>;
    setPolygons: React.Dispatch<React.SetStateAction<Polygon[]>>;
    observationMarkers: ObservationMarker[];
    markersRef: React.MutableRefObject<{ [key: string]: L.Layer }>;
    routeLineRef: React.MutableRefObject<L.Polyline | null>;
    setSelectedId: (id: string | null) => void;
    setSelectionType: (type: SelectionType | null) => void;
    setMode: (mode: Mode) => void;
    maxObsDist: number;
    // A drag that changed something: the route has unsaved edits
    onEdit?: () => void;
    // A drag has ended (whatever it did): the undo step it was part of is complete
    onGestureEnd?: () => void;
}

// A corner of a zone is drawn as a mark with a larger invisible hit area over it: both move.
const moveHandle = (markersRef: React.MutableRefObject<{ [key: string]: L.Layer }>, polyId: string, index: number, latlng: L.LatLng) => {
  for (const key of [`poly-handle-${polyId}-${index}`, `poly-mark-${polyId}-${index}`]) {
    const layer = markersRef.current[key] as L.CircleMarker | undefined;
    if (layer) layer.setLatLng(latlng);
  }
};

// [lat, lng] moved by how far the pointer has moved from [from] to [to]. The pointer is not on the centre of what is
// dragged (hit areas are larger than the marks), so a drag moves things by this and does not put them at the pointer.
const displaced = (lat: number, lng: number, from: L.LatLng, to: L.LatLng): L.LatLng => (
  L.latLng(lat + (to.lat - from.lat), lng + (to.lng - from.lng))
);

export default function useDragHandlers({
  mapRef,
  setRoutePoints,
  setStandalonePoints,
  setPolygons,
  observationMarkers,
  markersRef,
  routeLineRef,
  setSelectedId,
  setSelectionType,
  setMode,
  maxObsDist,
  onEdit,
  onGestureEnd,
}: useDragHandlersProps) {
  const dragRef = useRef<any>(null);
  // The drag callbacks live in map layers that are only redrawn when the route changes: they read the limit when the
  // drag preview is made, not the one of the render that drew them
  const maxObsDistRef = useRef(maxObsDist);
  maxObsDistRef.current = maxObsDist;

  // Fades the hidden gates and photos that dropping the dragged point as [tentative] would remove
  // and returns the route as the drop will leave it (hidden gates gone, the curves they split joined)
  const previewRemoval = (tentative: RoutePoint[]): RoutePoint[] => {
    const drag = dragRef.current;
    if (!drag) return tentative;
    if (!drag.preview) drag.preview = createDragPreview(markersRef, drag.initialPoints, observationMarkers, maxObsDistRef.current);
    return (drag.preview as DragPreview).update(tentative);
  };

  // The segments of the route as the drag leaves them (see routeRuns): the unknown legs and the extensions are drawn again
  // when the drag is dropped
  const drawRoute = (points: RoutePoint[]) => {
    const { segments } = routeRuns(points, []);
    routeLineRef.current?.setLatLngs(segments.map((run) => [
      L.latLng(run[0].from.lat, run[0].from.lng),
      ...run.flatMap((leg) => (leg.to.segmentType === 'curved' && hasControl(leg.to)
        ? getQuadraticBezierPoints(leg.from, leg.to, { lat: leg.to.controlLat, lng: leg.to.controlLng })
        : greatCircleLatLngs(leg.from, leg.to))),
    ]));
  };

  const handleDragMove = (e: L.LeafletMouseEvent) => {
    if (!dragRef.current) return;
    const { id, index, startLatLng, type, polyId, vertexIndex, initialPoints } = dragRef.current;

    // Threshold check to distinguish click from drag
    if (!dragRef.current.hasMoved) {
      const dist = e.latlng.distanceTo(startLatLng);
      if (dist > 5) dragRef.current.hasMoved = true;
    }

    if (dragRef.current.hasMoved) {
        const mapContainer = document.getElementById('map-container');
        if (mapContainer) {
            mapContainer.style.cursor = 'grabbing';
        }

      if (type === 'point') {
        // The pointer is not on the centre of the point (its hit area is larger than its mark): the point and its curve
        // controls move by how far the pointer has moved since the press, so a press off-centre moves nothing.
        const latDiff = e.latlng.lat - startLatLng.lat;
        const lngDiff = e.latlng.lng - startLatLng.lng;
        const origin = initialPoints[index];
        const moved = L.latLng(origin.lat + latDiff, origin.lng + lngDiff);

        // Update Marker Visual
        const group = markersRef.current[`point-${id}`] as L.FeatureGroup;
        if (group) {
          group.eachLayer(l => {
            if (l instanceof L.CircleMarker) l.setLatLng(moved);
          });
        }

        // Update Route Line Visual only for backbone route points
        if (dragRef.current.selectionType !== 'standalone_point' && routeLineRef.current) {
          const tempPoints = [...initialPoints];

          tempPoints[index] = { ...tempPoints[index], lat: moved.lat, lng: moved.lng };
          
          if (tempPoints[index].segmentType === 'curved') {
            tempPoints[index].controlLat += latDiff;
            tempPoints[index].controlLng += lngDiff;
          }
          if (index < tempPoints.length - 1) {
            const next = tempPoints[index + 1];
            if (next.segmentType === 'curved') {
              tempPoints[index + 1] = { ...next, 
                controlLat: next.controlLat + latDiff, 
                controlLng: next.controlLng + lngDiff 
              };
            }
          }

          drawRoute(previewRemoval(tempPoints));
        }
      } else if (type === 'curve_control') {
        // The handle moves by the pointer's movement since the press, not to the pointer (the press is off its centre)
        const controlAt = displaced(initialPoints[index].controlLat, initialPoints[index].controlLng, startLatLng, e.latlng);
        const handle = markersRef.current[`curve-handle-${id}`] as L.CircleMarker;
        if (handle) handle.setLatLng(controlAt);

        const dash = markersRef.current[`curve-dash-${id}`] as L.Polyline;
        if (dash) {
           const p = initialPoints[index];
           // A dummy-branch waypoint's leg starts at its previous branch point, not the point before it in the list
           const prev = dragRef.current.previous ?? initialPoints[index - 1];
           dash.setLatLngs([[prev.lat, prev.lng], controlAt, [p.lat, p.lng]]);
        }

        if (routeLineRef.current && dragRef.current.selectionType !== 'standalone_point') {
          const tempPoints = [...initialPoints];
          tempPoints[index] = { ...tempPoints[index], controlLat: controlAt.lat, controlLng: controlAt.lng };
          
          drawRoute(previewRemoval(tempPoints));
        }
      } else if (type === 'poly_vertex') {
        const corner = initialPoints[vertexIndex];
        const cornerAt = displaced(corner.lat, corner.lng, startLatLng, e.latlng);
        moveHandle(markersRef, polyId, vertexIndex, cornerAt);

        const polyLayer = markersRef.current[`poly-${polyId}`] as L.Polygon;
        if (polyLayer) {
          const latlngs = polyLayer.getLatLngs() as any;
          // Handle nested arrays in Leaflet latlngs
          const ring = Array.isArray(latlngs[0]) ? latlngs[0] : latlngs;
          
          if (vertexIndex < ring.length) {
            ring[vertexIndex] = cornerAt;
          } else {
            // New vertex from ghost point, not yet in layer
            ring.splice(vertexIndex, 0, cornerAt);
          }
          polyLayer.setLatLngs(latlngs);
        }
      } else if (type === 'poly_body') {
        const latDiff = e.latlng.lat - startLatLng.lat;
        const lngDiff = e.latlng.lng - startLatLng.lng;

        const currentPoints = initialPoints.map((p: RoutePoint) => ({
          lat: p.lat + latDiff,
          lng: p.lng + lngDiff
        }));

        const polyLayer = markersRef.current[`poly-${polyId}`] as L.Polygon;
        if (polyLayer) {
          polyLayer.setLatLngs([currentPoints.map(p => [p.lat, p.lng])]);
        }

        currentPoints.forEach((p, idx) => moveHandle(markersRef, polyId, idx, L.latLng(p.lat, p.lng)));
      }
    }
  };

  const handleDragEnd = (e: L.LeafletMouseEvent) => {
    try {
      endDrag(e);
    } finally {
      onGestureEnd?.();
    }
  };

  const endDrag = (e: L.LeafletMouseEvent) => {
    if (!dragRef.current) return;
    const { id, hasMoved, type, polyId, vertexIndex, initialPoints, startLatLng } = dragRef.current;
    const map = mapRef.current;
    // Whatever the drop does is drawn by the redraw; this puts a drag that changed nothing back as it was
    dragRef.current.preview?.clear();

    if (map) {
        map.dragging.enable();
        map.off('mousemove', handleDragMove);
        map.off('mouseup', handleDragEnd);
    }
    const mapContainer = document.getElementById('map-container');
    if (mapContainer) {
        mapContainer.style.cursor = '';
    }

    if (hasMoved) {
      // Any drag that moved something (a point, a curve handle, a zone) is an unsaved edit
      onEdit?.();
      if (type === 'point') {
        // The point and its controls all move by the pointer's movement since the press (see handleDragMove)
        const latDiff = e.latlng.lat - startLatLng.lat;
        const lngDiff = e.latlng.lng - startLatLng.lng;

        if (dragRef.current.selectionType === 'standalone_point') {
          setStandalonePoints(prev => {
            const moved = prev.find((p) => p.id === id);
            const next = moved ? nextOnDummyBranch(moved, prev) : undefined;
            return prev.map((p: RoutePoint) => {
              // The curve handles of the legs into and out of a dummy point move along with it
              const shifted = (p.id === id || p.id === next?.id) && p.segmentType === 'curved' && hasControl(p)
                ? { ...p, controlLat: p.controlLat + latDiff, controlLng: p.controlLng + lngDiff }
                : p;
              return p.id === id ? { ...shifted, lat: p.lat + latDiff, lng: p.lng + lngDiff } : shifted;
            });
          });
          dragRef.current = null;
          return;
        }

        setRoutePoints(prev => {
          const movedIndex = prev.findIndex(p => p.id === id);
          const newPoints = prev.map((p, i) => {
            if (i === movedIndex) {
               const updated = { ...p, lat: p.lat + latDiff, lng: p.lng + lngDiff };
               if (p.segmentType === 'curved') {
                 updated.controlLat! += latDiff;
                 updated.controlLng! += lngDiff;
               }
               return updated;
            }
            if (i === movedIndex + 1 && p.segmentType === 'curved') {
               return { ...p, controlLat: p.controlLat! + latDiff, controlLng: p.controlLng! + lngDiff };
            }
            return p;
          });

          return newPoints;
        });
        // A trigger's first dummy leg starts at it: that curve handle moves along too
        setStandalonePoints(prev => {
          const moved = initialPoints.find((p: RoutePoint) => p.id === id);
          const first = moved ? nextOnDummyBranch(moved, prev) : undefined;
          if (!first || first.segmentType !== 'curved' || !hasControl(first)) return prev;
          return prev.map((p) => (p.id === first.id
            ? { ...p, controlLat: p.controlLat! + latDiff, controlLng: p.controlLng! + lngDiff }
            : p));
        });
      } else if (type === 'curve_control') {
        const setPoints = dragRef.current.selectionType === 'standalone_point' ? setStandalonePoints : setRoutePoints;
        setPoints(prev => prev.map(p => {
          if (p.id === id) {
            const at = displaced(p.controlLat!, p.controlLng!, startLatLng, e.latlng);
            return { ...p, controlLat: at.lat, controlLng: at.lng };
          }
          return p;
        }));
      } else if (type === 'poly_vertex') {
        setPolygons(prev => prev.map(p => {
          if (p.id !== polyId) return p;
          const newPoints = [...p.points];
          const corner = initialPoints[vertexIndex];
          const at = displaced(corner.lat, corner.lng, startLatLng, e.latlng);
          newPoints[vertexIndex] = { lat: at.lat, lng: at.lng };
          return { ...p, points: newPoints };
        }));
      } else if (type === 'poly_body') {
        const latDiff = e.latlng.lat - startLatLng.lat;
        const lngDiff = e.latlng.lng - startLatLng.lng;
        setPolygons(prev => prev.map(p => {
          if (p.id !== polyId) return p;
          const newPoints = initialPoints.map((pt: RoutePoint) => ({
            lat: pt.lat + latDiff,
            lng: pt.lng + lngDiff
          }));
          return { ...p, points: newPoints };
        }));
      }
    } else {
      // Click
      if (type === 'point') {
        // The mode first: the selection can start a guide step that sets it (see selectPointByClick)
        selectPointByClick({ setMode, setSelectedId, setSelectionType }, id, dragRef.current.selectionType || 'point');
      } else if (type === 'poly_body' || type === 'poly_vertex') {
        setSelectedId(polyId);
        setSelectionType('polygon');
        setMode('view');
      }
    }
    
    setTimeout(() => {
      dragRef.current = null;
    }, 50);
  };

  return { handleDragMove, handleDragEnd, dragRef };
}