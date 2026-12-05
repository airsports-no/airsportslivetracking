import { useEffect, useRef } from 'react';
import L from 'leaflet';
import type { NavigationTask, ProhibitedZone } from '../../types';
import './WaypointLabel.css';
import { textLabel } from './textLabel';
import { zonePathStyle } from './zoneStyle';

interface Props {
  map: L.Map | null;
  navTask: NavigationTask | null;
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
