function formatTime(dt: Date): string {
  const hh = String(dt.getHours()).padStart(2, '0');
  const mm = String(dt.getMinutes()).padStart(2, '0');
  const ss = String(dt.getSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
}

/**
 * The map label of a gate: its name, and the selected contestant's required time where there is one and it scores. A
 * hidden gate of a task whose hidden gates are not timed (2.A1, the navigation task's hidden_gates_timed) has no
 * required time, so it shows none.
 */
export function waypointLabelText(
  waypoint: { name: string; type: string },
  gateTimes: Record<string, string> | null | undefined,
  hiddenGatesTimed: boolean = true,
): string {
  const time = gateTimes?.[waypoint.name];
  if (!time || (waypoint.type === 'secret' && !hiddenGatesTimed)) return waypoint.name;
  return `${waypoint.name} ${formatTime(new Date(time))}`;
}
