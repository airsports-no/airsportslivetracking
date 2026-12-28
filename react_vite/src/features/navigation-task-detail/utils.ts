export const formatTimeInZone = (iso: string | null | undefined, timeZone: string): string => {
  if (!iso) return '-';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '-';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone });
};

export const formatDateKeyInZone = (iso: string, timeZone: string): string => {
  const date = new Date(iso);
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(date);
};

export const formatDateHeadingInZone = (iso: string, timeZone: string): string =>
  new Intl.DateTimeFormat('en-US', { timeZone, weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' }).format(new Date(iso));

export const formatWindDirection = (degrees: number): string => String(Math.round(degrees)).padStart(3, '0');

export const formatWholeNumber = (value: number): string => String(Math.round(value));

/** Tmax (2.A1, the longest time allowed from SP to FP) is stored in seconds in task_config; the form takes minutes and seconds. */
export const CURVE_NAVIGATION_SUBTYPE = 'curve_navigation_time_estimation';

export const splitTmax = (seconds: unknown): { minutes: string; seconds: string } => {
  const total = Number(seconds);
  if (!Number.isFinite(total) || total <= 0) return { minutes: '', seconds: '' };
  return { minutes: String(Math.floor(total / 60)), seconds: String(Math.round(total % 60)) };
};

/** The Tmax in seconds from the two form fields, null (no limit) when both are empty or zero. */
export const joinTmax = (minutes: string, seconds: string): number | null => {
  const total = (Number(minutes) || 0) * 60 + (Number(seconds) || 0);
  return total > 0 ? Math.round(total) : null;
};

/**
 * Whether a calculator started or stopped between two polls of the running calculators ([contestant id]: running).
 * A contestant missing from a poll counts as not running.
 */
export const calculatorStatusChanged = (previous: Record<number, boolean>, next: Record<number, boolean>): boolean => {
  const ids = new Set([...Object.keys(previous), ...Object.keys(next)]);
  for (const id of ids) {
    if (Boolean(previous[Number(id)]) !== Boolean(next[Number(id)])) return true;
  }
  return false;
};

/**
 * For requests of which only the last one started counts: [start] returns a function that says whether its request is
 * still the latest, to be asked when the response arrives.
 */
export const createLatestGuard = () => {
  let counter = 0;
  return {
    start: (): (() => boolean) => {
      counter += 1;
      const mine = counter;
      return () => mine === counter;
    },
  };
};

/** The instant the flight crosses the starting point by its schedule: take-off plus its own minutes to the starting point. */
export const scheduledStartingPoint = (takeoffTime: string, minutesToStartingPoint: number): Date | null => {
  const takeoff = new Date(takeoffTime);
  if (Number.isNaN(takeoff.getTime())) return null;
  return new Date(takeoff.getTime() + (minutesToStartingPoint || 0) * 60_000);
};

/**
 * The flight's current starting-point time as a datetime-local value (browser time, whole seconds), for the field of
 * "Recalculate with new start time". Only for showing: sent back unchanged, the exact instant of
 * scheduledStartingPoint is sent instead, since a wall-clock time can be ambiguous (the hour repeated when daylight
 * saving time ends) and has no milliseconds.
 */
export const currentStartingPointValue = (takeoffTime: string, minutesToStartingPoint: number): string => {
  const date = scheduledStartingPoint(takeoffTime, minutesToStartingPoint);
  if (!date) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  );
};

/**
 * The group a task type is shown under ahead of its name ("CIMA · 2.B3 Duration"): the server's family label, which
 * for the CIMA tasks is not their calculator family ("Precision"), else the coarse family's label.
 */
export const taskTypeFamilyLabel = (definition: { family_label?: string | null; coarse_family_label: string }): string =>
  definition.family_label || definition.coarse_family_label;
