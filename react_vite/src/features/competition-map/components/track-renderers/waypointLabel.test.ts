import { describe, expect, it } from 'vitest';
import { waypointLabelText } from './waypointLabel';

const time = new Date(2026, 11, 27, 6, 31, 24).toISOString();

describe('waypointLabelText', () => {
  it('adds the required time of the selected contestant', () => {
    expect(waypointLabelText({ name: 'WP 2', type: 'tp' }, { 'WP 2': time })).toBe('WP 2 06:31:24');
    expect(waypointLabelText({ name: 'Secret 5', type: 'secret' }, { 'Secret 5': time })).toBe('Secret 5 06:31:24');
  });
  it('shows only the name without a contestant time', () => {
    expect(waypointLabelText({ name: 'WP 2', type: 'tp' }, null)).toBe('WP 2');
    expect(waypointLabelText({ name: 'WP 2', type: 'tp' }, {})).toBe('WP 2');
  });
  it('gives a hidden gate no time where hidden gates are not timed (2.A1)', () => {
    expect(waypointLabelText({ name: 'Secret 5', type: 'secret' }, { 'Secret 5': time }, false)).toBe('Secret 5');
    expect(waypointLabelText({ name: 'WP 2', type: 'tp' }, { 'WP 2': time }, false)).toBe('WP 2 06:31:24');
  });
});
