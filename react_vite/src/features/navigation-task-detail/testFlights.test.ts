import { describe, expect, it } from 'vitest';
import type { TestFlightErrorDefinition } from './api';
import {
  anyUnscored,
  buildRequest,
  changeErrorKey,
  initialParameterValues,
  isoToLocalInput,
  newErrorRow,
  rangeText,
  stateLabel,
  TestFlightsForm,
  validateForm,
} from './testFlights';

const timeOffset: TestFlightErrorDefinition = {
  key: 'time_offset',
  label: 'Late or early at a gate',
  description: 'Crosses the gate late.',
  parameters: [
    { name: 'gate', label: 'Gate', type: 'gate', default: 'SP', choices: ['SP', 'TP1'] },
    { name: 'seconds', label: 'Seconds late', type: 'seconds', default: 30, unit: 's' },
  ],
};
const landing: TestFlightErrorDefinition = { key: 'landing_outside_area', label: 'Landing outside', description: '', parameters: [] };
const definitions = [timeOffset, landing];

const form = (overrides: Partial<TestFlightsForm> = {}): TestFlightsForm => ({
  perfect: true,
  withErrors: false,
  errors: [],
  startTime: '',
  airSpeed: '70',
  ...overrides,
});

describe('initialParameterValues', () => {
  it('uses the defaults as text', () => {
    expect(initialParameterValues(timeOffset)).toEqual({ gate: 'SP', seconds: '30' });
  });
  it('falls back to the first choice of a gate without a default', () => {
    const definition = { ...timeOffset, parameters: [{ ...timeOffset.parameters[0], default: null }] };
    expect(initialParameterValues(definition)).toEqual({ gate: 'SP' });
  });
  it('has nothing for an error without parameters', () => {
    expect(initialParameterValues(landing)).toEqual({});
    expect(initialParameterValues(undefined)).toEqual({});
  });
  it('gives a changed row the values of its new error', () => {
    const row = newErrorRow(1, timeOffset);
    expect(changeErrorKey(row, landing)).toEqual({ id: 1, key: 'landing_outside_area', values: {} });
  });
});

describe('buildRequest', () => {
  it('sends numbers as numbers and only the parameters of the chosen error', () => {
    const row = { id: 1, key: 'time_offset', values: { gate: 'TP1', seconds: '-12.5', stale: 'x' } };
    const request = buildRequest(form({ withErrors: true, errors: [row], airSpeed: '90' }), definitions);
    expect(request.errors).toEqual([{ key: 'time_offset', gate: 'TP1', seconds: -12.5 }]);
    expect(request.air_speed).toBe(90);
    expect(request.with_errors).toBe(true);
    expect(request.perfect).toBe(true);
  });
  it('sends no errors when the flight with errors is not asked for', () => {
    const row = { id: 1, key: 'time_offset', values: { gate: 'SP', seconds: '30' } };
    expect(buildRequest(form({ errors: [row] }), definitions).errors).toEqual([]);
  });
  it('sends the start time as an instant, and null when empty', () => {
    expect(buildRequest(form(), definitions).start_time).toBeNull();
    const iso = buildRequest(form({ startTime: '2026-05-01T10:00' }), definitions).start_time;
    expect(iso).toBe(new Date('2026-05-01T10:00').toISOString());
  });
});

describe('validateForm', () => {
  const row = (values: Record<string, string>) => ({ id: 1, key: 'time_offset', values });
  it('accepts a perfect flight', () => {
    expect(validateForm(form(), definitions)).toBeNull();
  });
  it('asks for at least one flight', () => {
    expect(validateForm(form({ perfect: false }), definitions)).toBe('Choose at least one flight to create.');
  });
  it('asks for at least one error', () => {
    expect(validateForm(form({ perfect: false, withErrors: true }), definitions)).toBe('Add at least one error for the flight with errors.');
  });
  it('says when the task has no errors', () => {
    expect(validateForm(form({ withErrors: true }), [])).toBe('This type of task has no errors to choose from.');
  });
  it('asks for a number where there is none', () => {
    expect(validateForm(form({ withErrors: true, errors: [row({ gate: 'SP', seconds: '' })] }), definitions)).toBe(
      'Enter a number for "Seconds late" of "Late or early at a gate".'
    );
  });
  it('asks for a choice where there is none', () => {
    expect(validateForm(form({ withErrors: true, errors: [row({ gate: '', seconds: '5' })] }), definitions)).toBe(
      'Choose the gate of "Late or early at a gate".'
    );
  });
  it('names the error, parameter and range for a value outside the range', () => {
    const ranged = {
      ...timeOffset,
      parameters: [timeOffset.parameters[0], { ...timeOffset.parameters[1], min: -300, max: 300 }],
    };
    const bad = form({ withErrors: true, errors: [row({ gate: 'SP', seconds: '301' })] });
    expect(validateForm(bad, [ranged])).toBe('"Seconds late" of "Late or early at a gate" must be -300 to 300 s.');
    const good = form({ withErrors: true, errors: [row({ gate: 'SP', seconds: '300' })] });
    expect(validateForm(good, [ranged])).toBeNull();
  });
  it('refuses more than 20 errors', () => {
    const rows = Array.from({ length: 21 }, (_, id) => ({ id, key: 'landing_outside_area', values: {} }));
    expect(validateForm(form({ withErrors: true, errors: rows }), definitions)).toBe('A flight can have at most 20 errors.');
    expect(validateForm(form({ withErrors: true, errors: rows.slice(0, 20) }), definitions)).toBeNull();
  });
  it('accepts valid errors', () => {
    expect(validateForm(form({ withErrors: true, errors: [row({ gate: 'SP', seconds: '5' })] }), definitions)).toBeNull();
  });
  it('wants an air speed within the limits', () => {
    expect(validateForm(form({ airSpeed: '0' }), definitions)).toBe('The air speed must be between 20 and 400 knots.');
    expect(validateForm(form({ airSpeed: '' }), definitions)).toBe('The air speed must be between 20 and 400 knots.');
  });
});

describe('rangeText', () => {
  const p = { name: 'm', label: 'M', type: 'minutes', default: 5, unit: 'min' };
  it('words the limits', () => {
    expect(rangeText({ ...p, min: 1, max: 285 })).toBe('1 to 285 min');
    expect(rangeText({ ...p, min: 1 })).toBe('at least 1 min');
    expect(rangeText({ ...p, max: 9 })).toBe('at most 9 min');
    expect(rangeText(p)).toBeNull();
  });
});

describe('stateLabel and anyUnscored', () => {
  it('words the states', () => {
    expect(stateLabel('queued', null)).toBe('Waiting to be scored');
    expect(stateLabel('calculator_running', null)).toBe('Being scored');
    expect(stateLabel('scored', 12)).toBe('Scored: 12');
    expect(stateLabel('scored', null)).toBe('Scored');
    expect(stateLabel('failed', null)).toBe('Could not be scored');
  });
  it('is waiting while any flight is not scored', () => {
    expect(anyUnscored([{ state: 'scored' }, { state: 'queued' }])).toBe(true);
    expect(anyUnscored([{ state: 'scored' }])).toBe(false);
    expect(anyUnscored([])).toBe(false);
  });
  it('does not wait for a failed flight', () => {
    expect(anyUnscored([{ state: 'scored' }, { state: 'failed' }])).toBe(false);
    expect(anyUnscored([{ state: 'failed' }, { state: 'calculator_running' }])).toBe(true);
  });
});

describe('isoToLocalInput', () => {
  it('is empty for nothing and for garbage', () => {
    expect(isoToLocalInput(null)).toBe('');
    expect(isoToLocalInput('nonsense')).toBe('');
  });
  it('round-trips through the browser time zone', () => {
    const iso = new Date('2026-05-01T10:30').toISOString();
    expect(isoToLocalInput(iso)).toBe('2026-05-01T10:30');
  });
});
