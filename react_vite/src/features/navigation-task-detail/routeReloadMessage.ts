export const ROUTE_RELOAD_BLOCKED_MESSAGE =
  'This task has contestants, so its route cannot be reloaded. Make a new task from the route, or remove the contestants first.';

// The server refuses a reload as long as the task has contestants ("Cannot refresh the route as long as they are
// contestants"); say what to do about it. Any other failure keeps the server's own message.
export function routeReloadErrorMessage(err: unknown): string {
  const message = err instanceof Error ? err.message : '';
  if (/as long as they are contestants/i.test(message)) return ROUTE_RELOAD_BLOCKED_MESSAGE;
  return message || 'Failed to reload the route';
}
