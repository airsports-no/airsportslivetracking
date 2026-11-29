import React from 'react';
import { AlertTriangle, CheckCircle, Camera, Hexagon, Clock, Crosshair, Ruler } from 'lucide-react';
import { RoutePoint, Gate, ObservationMarker, Polygon, SelectionType } from '../../../types';
import { classifyRoute } from '../unknownLegSegments';

interface RouteListViewProps {
    routePoints: RoutePoint[];
    standalonePoints: RoutePoint[];
    gates: Gate[];
    observationMarkers: ObservationMarker[];
    polygons: Polygon[];
    validationErrors: string[];
    // Worth knowing, but the route is still valid (a bend at an unknown-leg point)
    validationWarnings?: string[];
    // What the task the route is made for still needs, in plain words ("Not finished: connect the segments"): the route is
    // not "valid" while it is not empty
    unfinished?: string[];
    // 2.A5: the points are listed by segment, with the unknown legs between them
    groupBySegment?: boolean;
    onSelect: (id: string, type: SelectionType) => void;
}

const RouteListView: React.FC<RouteListViewProps> = ({ 
  routePoints, 
  standalonePoints,
  gates, 
  observationMarkers, 
  polygons,
  validationErrors, 
  validationWarnings = [],
  unfinished = [],
  groupBySegment = false,
  onSelect 
}) => {
  const orderedRoutePoints = routePoints.filter((p) => (p.featureType || 'route_waypoint') === 'route_waypoint');
  const unknownLegTriggerOptions = orderedRoutePoints.filter((p) => p.type === 'ul');
  const pastThePoint = standalonePoints.filter((p) => p.featureType === 'dummy_branch_waypoint');
  const catalogueTurnpoints = standalonePoints.filter((p) => p.featureType === 'catalogue_turnpoint');
  const timedTurnpoints = standalonePoints.filter((p) => p.type === 'timed_turnpoint');
  const circleMarkers = standalonePoints.filter((p) => (
    p.featureType === 'circle_center_marker'
    || p.featureType === 'circle_start_marker'
    || p.featureType === 'circle_entry_marker'
    || p.featureType === 'circle_exit_marker'
  ));

  const getStandaloneBadge = (point: RoutePoint) => {
    switch (point.featureType) {
      case 'circle_center_marker':
        return 'center';
      case 'circle_start_marker':
        return 'start';
      case 'circle_entry_marker':
        return 'entry';
      case 'circle_exit_marker':
        return 'exit';
      default:
        return point.type;
    }
  };

  // 2.A5: the points by segment, with the unknown legs between the segments
  interface PointGroup {
    key: string;
    kind: 'segment' | 'unknown' | 'gap';
    title: string;
    note?: string;
    points: Array<{ point: RoutePoint; index: number }>;
    past: RoutePoint[];
  }
  const segmentGroups: PointGroup[] = [];
  if (groupBySegment) {
    const { segments } = classifyRoute(routePoints, standalonePoints);
    const indexOf = new Map(routePoints.map((point, index) => [point.id, index]));
    const entry = (point: RoutePoint) => ({ point, index: indexOf.get(point.id) ?? 0 });
    segments.forEach((segment, position) => {
      segmentGroups.push({
        key: `segment-${segment.index}`,
        kind: 'segment',
        title: `Segment ${segment.index + 1}`,
        points: segment.points.map(entry),
        past: segment.extension,
      });
      const next = segments[position + 1];
      if (!next) {
        // An unfinished route: unknown-leg points with no segment after them yet are still listed (and selectable)
        if (segment.connection.length > 0) {
          segmentGroups.push({
            key: `unknown-${segment.index}`,
            kind: 'unknown',
            title: 'Unknown leg',
            note: 'From the unknown-leg point; no segment follows it yet:',
            points: segment.connection.map(entry),
            past: [],
          });
        }
        return;
      }
      if (segment.connected) {
        segmentGroups.push({
          key: `unknown-${segment.index}`,
          kind: 'unknown',
          title: 'Unknown leg',
          note: `From the unknown-leg point to the start of segment ${next.index + 1}${segment.connection.length > 0 ? ', through:' : ''}`,
          points: segment.connection.map(entry),
          past: [],
        });
      } else {
        segmentGroups.push({
          key: `gap-${segment.index}`,
          kind: 'gap',
          title: 'Not connected yet',
          note: `Nothing joins segment ${segment.index + 1} to segment ${next.index + 1}: connect the segments.`,
          points: [],
          past: [],
        });
      }
    });
  }

  const renderRoutePoint = (p: RoutePoint, i: number) => (
    <li 
      key={p.id} 
      className="flex items-center justify-between p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm gap-2"
      onClick={() => onSelect(p.id, 'point')}
    >
      <div className="flex items-center gap-2 min-w-0 flex-1">
        <span className="font-mono text-[10px] w-4 opacity-50 flex-shrink-0 text-right">{i + 1}</span>
        <span className="font-medium truncate" title={p.name}>{p.name}</span>
        <div className="flex items-center gap-1 flex-shrink-0 opacity-70 border-l pl-1 border-base-300 ml-1">
          {p.isTiming && <Clock size={11} className="text-primary" />}
          {p.isPassing && <Crosshair size={11} className="text-secondary" />}
          <Ruler size={11} />
          <span className="text-[9px] font-bold">{(p.width / 1852).toFixed(1)}NM</span>
        </div>
      </div>
      <span className={`badge badge-sm flex-shrink-0 uppercase text-[9px] h-4 leading-none font-bold ${
        (p.type === 'sp') ? 'badge-success' :
        (p.type === 'fp') ? 'badge-error' :
        p.type === 'secret' ? 'badge-ghost' :
        p.type === 'ul' ? 'badge-accent' :
        'badge-info'
      }`}>
        {p.type}
      </span>
    </li>
  );

  return (
    <div className="space-y-6">
      <div className={`alert ${validationErrors.length > 0 || unfinished.length > 0 ? 'alert-warning' : 'alert-success'} shadow-sm text-sm py-2`}>
        <div className="w-full">
        <div className="flex items-center space-x-2 mb-2">
          {validationErrors.length > 0 || unfinished.length > 0 ? (
            <AlertTriangle className="text-amber-500" size={20} />
          ) : (
            <CheckCircle className="text-green-500" size={20} />
          )}
          <h3 className={`font-semibold ${validationErrors.length > 0 || unfinished.length > 0 ? 'text-amber-800' : 'text-green-800'}`}>
            {validationErrors.length > 0 ? "Route Issues" : unfinished.length > 0 ? "Not finished" : "Route Valid"}
          </h3>
        </div>
        {validationErrors.length > 0 && (
          <ul className="list-disc pl-5 text-xs text-amber-800 space-y-1">
            {validationErrors.map((e, i) => <li key={i}>{e}</li>)}
          </ul>
        )}
        {unfinished.length > 0 && (
          <ul className="list-disc pl-5 text-xs text-amber-800 space-y-1" data-testid="route-unfinished">
            {unfinished.map((item) => <li key={item}>{item}</li>)}
          </ul>
        )}
        </div>
      </div>

      {validationWarnings.length > 0 && (
        <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm" data-testid="route-warnings">
          <div className="flex items-center gap-2 mb-2">
            <AlertTriangle className="text-red-600" size={18} />
            <h3 className="font-semibold text-red-800">Warnings</h3>
          </div>
          <ul className="list-disc pl-5 text-xs text-red-800 space-y-1">
            {validationWarnings.map((warning, i) => <li key={i}>{warning}</li>)}
          </ul>
          <p className="text-[11px] text-red-700 mt-2">The route can still be saved.</p>
        </div>
      )}

      {groupBySegment ? (
        <div className="space-y-3" data-testid="route-segments">
          <h3 className="text-xs font-bold text-gray-500 uppercase">Route</h3>
          {segmentGroups.length === 0 && <p className="text-sm text-gray-400 italic">No route points added yet.</p>}
          {segmentGroups.map((group) => (
            <div key={group.key} data-group={group.kind}>
              <h4 className={`text-[11px] font-bold uppercase mb-1 ${group.kind === 'segment' ? 'text-indigo-700' : group.kind === 'unknown' ? 'text-amber-700' : 'text-gray-400'}`}>
                {group.title}
              </h4>
              {group.note && <p className="text-[11px] text-gray-400 mb-1">{group.note}</p>}
              <ul className="space-y-1">
                {group.points.map(({ point, index }) => renderRoutePoint(point, index))}
                {group.past.map((p) => (
                  <li
                    key={p.id}
                    className="flex items-center justify-between p-2 bg-base-100 border border-dashed rounded hover:bg-base-200 cursor-pointer text-sm gap-2 opacity-75"
                    onClick={() => onSelect(p.id, 'standalone_point')}
                  >
                    <span className="font-medium truncate" title={p.name}>{p.name}</span>
                    <span className="text-[10px] text-gray-500 flex-shrink-0">past the unknown-leg point</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      ) : (
      <div>
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-xs font-bold text-gray-500 uppercase">Route Backbone</h3>
        </div>
        {orderedRoutePoints.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No route backbone points added yet.</p>
        ) : (
          <ul className="space-y-1">
            {orderedRoutePoints.map((p, i) => renderRoutePoint(p, i))}
          </ul>
        )}
      </div>
      )}

      {!groupBySegment && (
      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Past an unknown-leg point</h3>
        {pastThePoint.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No waypoints past an unknown-leg point.</p>
        ) : (
          <ul className="space-y-1">
            {pastThePoint.map((p) => (
              <li
                key={p.id}
                className="p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm space-y-1"
                onClick={() => onSelect(p.id, 'standalone_point')}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate" title={p.name}>{p.name}</span>
                  <span className="badge badge-sm badge-neutral uppercase text-[9px] h-4 leading-none font-bold">past the point</span>
                </div>
                <div className="text-[11px] text-gray-500">
                  After the unknown-leg point {(unknownLegTriggerOptions.find((trigger) => trigger.id === p.triggerPointId)?.name) || 'unassigned'}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      )}

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Timed Turnpoints</h3>
        {timedTurnpoints.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No timed turnpoints.</p>
        ) : (
          <ul className="space-y-1">
            {timedTurnpoints.map((p) => (
              <li
                key={p.id}
                className="p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm space-y-1"
                onClick={() => onSelect(p.id, 'standalone_point')}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate" title={p.name}>{p.name}</span>
                  <span className="badge badge-sm badge-primary uppercase text-[9px] h-4 leading-none font-bold">timed</span>
                </div>
                <div className="text-[11px] text-gray-500">Crossing time declared per contestant</div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Catalogue Turnpoints</h3>
        {catalogueTurnpoints.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No catalogue turnpoints.</p>
        ) : (
          <ul className="space-y-1">
            {catalogueTurnpoints.map((p) => (
              <li 
                key={p.id}
                className="p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm space-y-1"
                onClick={() => onSelect(p.id, 'standalone_point')}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate" title={p.name}>{p.name}</span>
                  <span className="badge badge-sm badge-secondary uppercase text-[9px] h-4 leading-none font-bold">catalogue</span>
                </div>
                <div className="text-[11px] text-gray-500">
                  {p.scoreValue != null ? `Score ${p.scoreValue}` : 'No score value'}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Circle Markers</h3>
        {circleMarkers.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No circle markers.</p>
        ) : (
          <ul className="space-y-1">
            {circleMarkers.map((p) => (
              <li
                key={p.id}
                className="p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm space-y-1"
                onClick={() => onSelect(p.id, 'standalone_point')}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate" title={p.name}>{p.name}</span>
                  <span className="badge badge-sm badge-accent uppercase text-[9px] h-4 leading-none font-bold">{getStandaloneBadge(p)}</span>
                </div>
                <div className="text-[11px] text-gray-500">{p.featureType?.replace('_marker', '').replaceAll('_', ' ')}</div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Auxiliary Gates</h3>
        {gates.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No landing/takeoff gates.</p>
        ) : (
          <ul className="space-y-1">
            {gates.map((g) => (
              <li 
                key={g.id} 
                className="flex items-center justify-between p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm"
                onClick={() => onSelect(g.id, 'gate')}
              >
                <span className="font-medium">{g.name}</span>
                <span className={`badge badge-sm ${
                  g.type === 'landing' ? 'badge-primary' : 'badge-warning'
                }`}>
                  {g.type}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Observation Photos</h3>
        {observationMarkers.length === 0 ? (
          <p className="text-sm text-gray-400 italic">No observation markers.</p>
        ) : (
          <ul className="space-y-1">
            {observationMarkers.map((m) => (
              <li 
                key={m.id} 
                className="flex items-center justify-between p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm"
                onClick={() => onSelect(m.id, 'observation')}
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{m.name}</div>
                  {m.targetName && <div className="text-[11px] text-gray-500 truncate">Target: {m.targetName}</div>}
                </div>
                <Camera size={14} className="text-yellow-600 flex-shrink-0" />
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-xs font-bold text-gray-500 uppercase mb-2">Zones</h3>
        {(!polygons || polygons.length === 0) ? (
          <p className="text-sm text-gray-400 italic">No zones defined.</p>
        ) : (
          <ul className="space-y-1">
            {polygons.map((p) => (
              <li 
                key={p.id} 
                className="flex items-center justify-between p-2 bg-base-100 border rounded hover:bg-base-200 cursor-pointer text-sm"
                onClick={() => onSelect(p.id, 'polygon')}
              >
                <span className="font-medium">{p.name}</span>
                <span className={`badge badge-sm ${
                  p.type === 'prohibited' ? 'badge-error' :
                  p.type === 'penalty' ? 'badge-warning' :
                  p.type === 'duration_landing_area' ? 'badge-success' :
                  'badge-info'
                }`}>
                  {p.type}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
};

export default RouteListView;
