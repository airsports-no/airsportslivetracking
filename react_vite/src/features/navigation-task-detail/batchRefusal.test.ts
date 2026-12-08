import { describe, expect, it } from 'vitest';
import { batchRefusalMessage } from './api';

describe('batchRefusalMessage', () => {
  it('reads the reason of a refused batch', () => {
    expect(batchRefusalMessage({ detail: '#1 Ann: a wind of 40 kt leaves no ground speed.' })).toContain('ground speed');
  });
  it('reads invalid input', () => {
    expect(batchRefusalMessage({ non_field_errors: ['Choose what to update.'] })).toBe('Choose what to update.');
    expect(batchRefusalMessage({ time_shift_minutes: ['Ensure this value is less than or equal to 2880.'] })).toContain('2880');
  });
  it('gives nothing for a body without a message', () => {
    expect(batchRefusalMessage(null)).toBeNull();
    expect(batchRefusalMessage({})).toBeNull();
  });
});
