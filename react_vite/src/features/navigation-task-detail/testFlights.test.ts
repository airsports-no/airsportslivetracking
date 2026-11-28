import { describe, expect, it } from 'vitest';
import type { TestFlightErrorDefinition } from './api';
import {
  anyUnscored,
  buildRequest,
  changeErrorKey,
  initialParameterValues,
  isoToLocalInput,
  newErrorRow,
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
  it('accepts valid errors', () => {
    expect(validateForm(form({ withErrors: true, errors: [row({ gate: 'SP', seconds: '5' })] }), definitions)).toBeNull();
  });
  it('wants a positive air speed', () => {
    expect(validateForm(form({ airSpeed: '0' }), definitions)).toBe('The air speed must be a number of knots above zero.');
    expect(validateForm(form({ airSpeed: '' }), definitions)).toBe('The air speed must be a number of knots above zero.');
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
