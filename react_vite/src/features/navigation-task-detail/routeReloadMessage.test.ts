import { describe, expect, it } from 'vitest';
import { ROUTE_RELOAD_BLOCKED_MESSAGE, routeReloadErrorMessage } from './routeReloadMessage';

describe('routeReloadErrorMessage', () => {
  it('explains the refusal because of contestants', () => {
    const err = new Error('Failed to reload the route: Cannot refresh the route as long as they are contestants');
    expect(routeReloadErrorMessage(err)).toBe(ROUTE_RELOAD_BLOCKED_MESSAGE);
    expect(ROUTE_RELOAD_BLOCKED_MESSAGE).toContain('remove the contestants');
  });

  it('keeps a more specific server message', () => {
    expect(routeReloadErrorMessage(new Error('Failed to reload the route: The linked route was deleted'))).toBe(
      'Failed to reload the route: The linked route was deleted'
    );
  });

  it('falls back to a generic sentence', () => {
    expect(routeReloadErrorMessage(new Error(''))).toBe('Failed to reload the route');
    expect(routeReloadErrorMessage(undefined)).toBe('Failed to reload the route');
  });
});
