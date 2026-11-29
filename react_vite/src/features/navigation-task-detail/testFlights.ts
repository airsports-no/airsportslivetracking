import type { TestFlightErrorDefinition, TestFlightParameter, TestFlightsRequest, TestFlightState } from './api';

export type ParameterValue = string | boolean;

/** One chosen error of the flight with errors: its key and what is typed in each of its parameters (as text, for the inputs). */
export interface ErrorRow {
  id: number;
  key: string;
  values: Record<string, ParameterValue>;
}

export interface TestFlightsForm {
  perfect: boolean;
  withErrors: boolean;
  errors: ErrorRow[];
  /** As a datetime-local input holds it (the browser's local time), empty for the server's default */
  startTime: string;
  airSpeed: string;
}

/** The most errors one request may hold (the backend refuses more). */
export const MAX_ERRORS = 20;
export const MIN_AIR_SPEED = 20;
export const MAX_AIR_SPEED = 400;

/** The allowed range of a numeric parameter in words, e.g. "1 to 285 min", or null when it has no limits. */
export function rangeText(parameter: TestFlightParameter): string | null {
  const { min, max, unit } = parameter;
  const suffix = unit ? ` ${unit}` : '';
  if (min !== undefined && max !== undefined) return `${min} to ${max}${suffix}`;
  if (min !== undefined) return `at least ${min}${suffix}`;
  if (max !== undefined) return `at most ${max}${suffix}`;
  return null;
}

/** What is wrong with the text of a numeric parameter (not a number, or outside its range), or null when it is fine. */
export function parameterProblem(parameter: TestFlightParameter, value: ParameterValue | undefined, errorLabel: string): string | null {
  const number = parameterNumber(value);
  if (number === null) return `Enter a number for "${parameter.label}" of "${errorLabel}".`;
  const range = rangeText(parameter);
  if ((parameter.min !== undefined && number < parameter.min) || (parameter.max !== undefined && number > parameter.max)) {
    return `"${parameter.label}" of "${errorLabel}" must be ${range}.`;
  }
  return null;
}

const isFlag = (parameter: TestFlightParameter) => parameter.type === 'flag';

/** What an error's inputs hold when it is chosen: each parameter's default (the first choice for a gate without one). */
export function initialParameterValues(definition: TestFlightErrorDefinition | undefined): Record<string, ParameterValue> {
  const values: Record<string, ParameterValue> = {};
  for (const parameter of definition?.parameters ?? []) {
    if (isFlag(parameter)) {
      values[parameter.name] = Boolean(parameter.default);
    } else if (parameter.default !== null && parameter.default !== undefined) {
      values[parameter.name] = String(parameter.default);
    } else {
      values[parameter.name] = parameter.choices?.[0] ?? '';
    }
  }
  return values;
}

export function newErrorRow(id: number, definition: TestFlightErrorDefinition | undefined): ErrorRow {
  return { id, key: definition?.key ?? '', values: initialParameterValues(definition) };
}

/** The same row for another error: the values are those of the new error, not those of the old one. */
export function changeErrorKey(row: ErrorRow, definition: TestFlightErrorDefinition): ErrorRow {
  return { ...row, key: definition.key, values: initialParameterValues(definition) };
}

export function parameterNumber(value: ParameterValue | undefined): number | null {
  if (typeof value !== 'string' || value.trim() === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function startTimeToIso(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** The body to post: numbers as numbers, only the parameters of the chosen error, errors only when the flight with errors is asked for. */
export function buildRequest(
  form: TestFlightsForm,
  definitions: TestFlightErrorDefinition[]
): TestFlightsRequest {
  const errors = form.withErrors
    ? form.errors.map((row) => {
        const definition = definitions.find((item) => item.key === row.key);
        const body: Record<string, string | number | boolean | null> = { key: row.key };
        for (const parameter of definition?.parameters ?? []) {
          const value = row.values[parameter.name];
          if (isFlag(parameter)) body[parameter.name] = Boolean(value);
          else if (parameter.choices) body[parameter.name] = typeof value === 'string' ? value : '';
          else body[parameter.name] = parameterNumber(value);
        }
        return body;
      })
    : [];
  const airSpeed = parameterNumber(form.airSpeed);
  return {
    perfect: form.perfect,
    with_errors: form.withErrors,
    errors,
    start_time: startTimeToIso(form.startTime),
    air_speed: airSpeed,
  };
}

/** What is wrong with the form, in words, or null when it can be sent. The first problem found. */
export function validateForm(form: TestFlightsForm, definitions: TestFlightErrorDefinition[]): string | null {
  if (!form.perfect && !form.withErrors) return 'Choose at least one flight to create.';
  if (form.withErrors) {
    if (definitions.length === 0) return 'This type of task has no errors to choose from.';
    if (form.errors.length === 0) return 'Add at least one error for the flight with errors.';
    if (form.errors.length > MAX_ERRORS) return `A flight can have at most ${MAX_ERRORS} errors.`;
    for (const row of form.errors) {
      const definition = definitions.find((item) => item.key === row.key);
      if (!definition) return 'Choose the type of every error.';
      for (const parameter of definition.parameters) {
        if (isFlag(parameter)) continue;
        const value = row.values[parameter.name];
        if (parameter.choices) {
          if (typeof value !== 'string' || value === '') return `Choose the ${parameter.label.toLowerCase()} of "${definition.label}".`;
        } else {
          const problem = parameterProblem(parameter, value, definition.label);
          if (problem) return problem;
        }
      }
    }
  }
  if (form.startTime && startTimeToIso(form.startTime) === null) return 'The start time is not a valid date and time.';
  const airSpeed = parameterNumber(form.airSpeed);
  if (airSpeed === null || airSpeed < MIN_AIR_SPEED || airSpeed > MAX_AIR_SPEED) {
    return `The air speed must be between ${MIN_AIR_SPEED} and ${MAX_AIR_SPEED} knots.`;
  }
  return null;
}

/** The state of a test flight, in words. */
export function stateLabel(state: TestFlightState | string, score: number | null | undefined): string {
  switch (state) {
    case 'queued':
      return 'Waiting to be scored';
    case 'calculator_running':
      return 'Being scored';
    case 'scored':
      return score === null || score === undefined ? 'Scored' : `Scored: ${score}`;
    case 'failed':
      return 'Could not be scored';
    default:
      return state;
  }
}

/** Some flight is still waiting to be scored, so the status is worth refreshing; a failed flight is not waiting. */
export const anyUnscored = (flights: { state: string }[]): boolean =>
  flights.some((flight) => flight.state !== 'scored' && flight.state !== 'failed');

/** An ISO instant as a datetime-local input holds it, in the browser's local time (as the neighbouring modals do). */
export function isoToLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
