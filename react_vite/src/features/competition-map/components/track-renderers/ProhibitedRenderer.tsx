import { useEffect, useRef } from 'react';
import L from 'leaflet';
import type { NavigationTask, ProhibitedZone } from '../../types';
import './WaypointLabel.css';
import { textLabel } from './textLabel';

interface Props {
  map: L.Map | null;
  navTask: NavigationTask | null;
}

// The same blue as the route editor's info zones (route-editor/components/map/renderers.ts), so editor and live map agree.
export const INFO_ZONE_COLOR = '#3b82f6';

// An info zone costs nothing, so it is drawn calmer than the zones that cost points, but still clearly: a dashed 2 px
// outline and a light fill that reads on both the street map and satellite imagery.
export function zonePathStyle(type: string): L.PathOptions {
  let color = 'red';
  if (type === 'penalty') color = 'orange';
  else if (type === 'info') return { color: INFO_ZONE_COLOR, weight: 2, dashArray: '6 4', fillColor: INFO_ZONE_COLOR, fillOpacity: 0.25 };
  else if (type === 'gate') color = 'blue';
  // Matches the route editor's duration_landing_area colour (#22c55e) - this
  // is an allowed landing area, not a prohibited/penalty zone, so it should
  // not default to the alarming red used for unrecognised zone types.
  else if (type === 'duration_landing_area') color = '#22c55e';
  return { color, weight: 1 };
}

function drawProhibitedZone(map: L.Map, zone: ProhibitedZone): L.Polygon {
  const p = L.polygon(zone.path.map((c: [number, number]) => [c[1], c[0]]), zonePathStyle(zone.type)).addTo(map);

  const options: L.TooltipOptions = {
    permanent: true,
    direction: 'center',
    // The same label as the gates', its edge in the zone's colour.
    className: `prohibitedTooltip waypoint-label zone-label-${zone.type}`,
  };
  if (zone.tooltip_position) {
    options.offset = [zone.tooltip_position[0], zone.tooltip_position[1]];
  }
  if (zone.type === 'gate') {
    options.permanent = false;
  }

  p.bindTooltip(textLabel(zone.name), options);
  if (options.permanent) {
    p.openTooltip();
  }

  return p;
}


export default function ProhibitedRenderer({ map, navTask }: Props) {
  const layersRef = useRef<L.Layer[]>([]);

  useEffect(() => {
    if (!map || !navTask) return;

    // Clear previous layers
    layersRef.current.forEach(layer => layer.remove());
    layersRef.current = [];

    const layers: L.Layer[] = [];
    for (const zone of navTask.route.prohibited_set) {
      layers.push(drawProhibitedZone(map, zone));
    }
    layersRef.current = layers;

    return () => {
      layersRef.current.forEach(layer => layer.remove());
      layersRef.current = [];
    };
  }, [map, navTask]);

  return null;
}
