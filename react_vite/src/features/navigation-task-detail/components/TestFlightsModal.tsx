import React, { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import {
  createTestFlights,
  fetchTestFlights,
  removeTestFlights,
  TestFlightsCreated,
  TestFlightsInfo,
  TestFlightStatus,
} from '../api';
import {
  anyUnscored,
  buildRequest,
  changeErrorKey,
  ErrorRow,
  isoToLocalInput,
  MAX_AIR_SPEED,
  MAX_ERRORS,
  MIN_AIR_SPEED,
  newErrorRow,
  parameterProblem,
  rangeText,
  stateLabel,
  validateForm,
} from '../testFlights';

export interface TestFlightsModalHandle {
  open: () => void;
}

interface TestFlightsModalProps {
  contestId: number;
  navigationTaskId: number;
  /** Called after test flights were created or removed, so the page's contestant list is loaded again */
  onChanged: () => void;
}

const REFRESH_INTERVAL_MS = 4000;

/**
 * Creates generated test flights of the task (a perfect one and/or one with chosen errors), shows how they are
 * scored and removes them again. The flights are made by display.services.test_flights.
 */
const TestFlightsModal = forwardRef<TestFlightsModalHandle, TestFlightsModalProps>(
  ({ contestId, navigationTaskId, onChanged }, ref) => {
    const dialogRef = useRef<HTMLDialogElement>(null);
    const nextRowId = useRef(1);
    const onChangedRef = useRef(onChanged);
    onChangedRef.current = onChanged;
    // Bumped whenever the list is set from a create or a remove: a status request that was sent before that is stale
    const flightsVersion = useRef(0);
    const [isOpen, setIsOpen] = useState(false);
    const [info, setInfo] = useState<TestFlightsInfo | null>(null);
    const [loading, setLoading] = useState(false);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [perfect, setPerfect] = useState(true);
    const [withErrors, setWithErrors] = useState(false);
    const [errorRows, setErrorRows] = useState<ErrorRow[]>([]);
    const [startTime, setStartTime] = useState('');
    const [airSpeed, setAirSpeed] = useState('');
    const [creating, setCreating] = useState(false);
    const [createError, setCreateError] = useState<string | null>(null);
    const [created, setCreated] = useState<TestFlightsCreated | null>(null);
    const [flights, setFlights] = useState<TestFlightStatus[]>([]);
    const [confirmingRemove, setConfirmingRemove] = useState(false);
    const [removing, setRemoving] = useState(false);
    const [removeError, setRemoveError] = useState<string | null>(null);

    const definitions = info?.errors ?? [];
    const noErrorsOffered = info !== null && definitions.length === 0;

    const load = useCallback(async () => {
      setLoading(true);
      setLoadError(null);
      try {
        const result = await fetchTestFlights(contestId, navigationTaskId);
        setInfo(result);
        setFlights(result.flights);
        setStartTime(isoToLocalInput(result.defaults.start_time));
        setAirSpeed(String(result.defaults.air_speed));
        if (result.errors.length === 0) setWithErrors(false);
      } catch (err: any) {
        setLoadError(err.message || 'Failed to load the test flights');
      } finally {
        setLoading(false);
      }
    }, [contestId, navigationTaskId]);

    useImperativeHandle(ref, () => ({
      open: () => {
        setInfo(null);
        setPerfect(true);
        setWithErrors(false);
        setErrorRows([]);
        setCreated(null);
        setCreateError(null);
        setRemoveError(null);
        setConfirmingRemove(false);
        setIsOpen(true);
        dialogRef.current?.showModal();
        void load();
      },
    }));

    // While a flight is not scored yet the status is refreshed, for as long as the modal is open
    const waiting = isOpen && anyUnscored(flights);
    useEffect(() => {
      if (!waiting) return undefined;
      // One poll at a time: a slow answer must not be overtaken by a later one and then overwrite it
      let inFlight = false;
      const timer = window.setInterval(async () => {
        if (inFlight) return;
        inFlight = true;
        try {
          const version = flightsVersion.current;
          const result = await fetchTestFlights(contestId, navigationTaskId);
          if (version !== flightsVersion.current) return;
          setFlights(result.flights);
          if (!anyUnscored(result.flights)) onChangedRef.current();
        } catch {
          // The next refresh tries again
        } finally {
          inFlight = false;
        }
      }, REFRESH_INTERVAL_MS);
      return () => window.clearInterval(timer);
    }, [waiting, contestId, navigationTaskId]);

    const close = () => dialogRef.current?.close();

    const form = { perfect, withErrors, errors: errorRows, startTime, airSpeed };
    const problem = validateForm(form, definitions);

    const addError = () => {
      const row = newErrorRow(nextRowId.current++, definitions[0]);
      setErrorRows((previous) => [...previous, row]);
    };

    const toggleWithErrors = (checked: boolean) => {
      setWithErrors(checked);
      if (checked && errorRows.length === 0 && definitions.length > 0) addError();
    };

    const handleCreate = async (event: React.FormEvent) => {
      event.preventDefault();
      if (problem || creating || removing) return;
      setCreating(true);
      setCreateError(null);
      setCreated(null);
      try {
        const result = await createTestFlights(contestId, navigationTaskId, buildRequest(form, definitions));
        setCreated(result);
        flightsVersion.current += 1;
        setFlights(result.status);
        onChanged();
      } catch (err: any) {
        setCreateError(err.message || 'Failed to create the test flights');
        // The flights may exist although they could not be queued (503): show what there is
        try {
          const result = await fetchTestFlights(contestId, navigationTaskId);
          flightsVersion.current += 1;
          setFlights(result.flights);
          onChanged();
        } catch {
          // The list stays as it was
        }
      } finally {
        setCreating(false);
      }
    };

    const handleRemove = async () => {
      if (removing || creating) return;
      setRemoving(true);
      setRemoveError(null);
      try {
        await removeTestFlights(contestId, navigationTaskId);
        flightsVersion.current += 1;
        setFlights([]);
        setCreated(null);
        setConfirmingRemove(false);
        onChanged();
      } catch (err: any) {
        setRemoveError(err.message || 'Failed to remove the test flights');
      } finally {
        setRemoving(false);
      }
    };

    return (
      <dialog ref={dialogRef} className="modal" onClose={() => setIsOpen(false)}>
        <div className="modal-box max-w-2xl">
          <button type="button" className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2" onClick={close} aria-label="Close">
            ✕
          </button>
          <h3 className="font-bold text-lg mb-1">Test flights</h3>
          <p className="text-sm opacity-70 mb-3">
            Make generated flights of this task to try the scoring, or to show what a flight looks like. They are named as test
            flights in the lists.
          </p>

          <div className="alert alert-warning text-sm mb-3" role="note">
            <span>
              A test flight is scored like any other contestant. In tasks where the scores are relative to the best flight, test
              flights therefore change the other pilots&apos; scores until they are removed. They do not count against the
              contest&apos;s contestant limit. Creating test flights again replaces the existing ones.
            </span>
          </div>

          {loading && !info && (
            <p className="flex items-center gap-2 py-4" role="status">
              <span className="loading loading-spinner loading-sm" /> Loading…
            </p>
          )}

          {loadError && (
            <div className="py-2 flex flex-col gap-2" role="alert">
              <p className="text-error">{loadError}</p>
              <button type="button" className="btn btn-sm self-start" onClick={() => void load()}>
                Try again
              </button>
            </div>
          )}

          {info && (
            <form onSubmit={handleCreate} className="flex flex-col gap-3">
              <div className="flex flex-col gap-1">
                <label className="label cursor-pointer justify-start gap-2 py-0">
                  <input type="checkbox" className="checkbox checkbox-sm" checked={perfect} onChange={(e) => setPerfect(e.target.checked)} />
                  <span className="label-text">A flight without errors</span>
                </label>
                <label className="label cursor-pointer justify-start gap-2 py-0">
                  <input
                    type="checkbox"
                    className="checkbox checkbox-sm"
                    checked={withErrors}
                    disabled={noErrorsOffered}
                    onChange={(e) => toggleWithErrors(e.target.checked)}
                  />
                  <span className="label-text">A flight with errors</span>
                </label>
                {noErrorsOffered && (
                  <p className="text-xs opacity-70 ml-8">This type of task has no errors to choose from.</p>
                )}
              </div>

              {withErrors && !noErrorsOffered && (
                <div className="flex flex-col gap-2" aria-label="Errors of the flight">
                  {errorRows.map((row, index) => {
                    const definition = definitions.find((item) => item.key === row.key);
                    return (
                      <div key={row.id} className="rounded-box border border-base-300 p-2 flex flex-col gap-2" data-testid="error-row">
                        <div className="flex items-end gap-2">
                          <label className="form-control flex-1">
                            <span className="label-text text-xs">Error {index + 1}</span>
                            <select
                              className="select select-bordered select-sm w-full"
                              value={row.key}
                              onChange={(e) => {
                                const next = definitions.find((item) => item.key === e.target.value);
                                if (next) setErrorRows((previous) => previous.map((item) => (item.id === row.id ? changeErrorKey(item, next) : item)));
                              }}
                            >
                              {definitions.map((item) => (
                                <option key={item.key} value={item.key}>
                                  {item.label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost btn-square"
                            onClick={() => setErrorRows((previous) => previous.filter((item) => item.id !== row.id))}
                            aria-label={`Remove error ${index + 1}`}
                          >
                            <Trash2 size={16} />
                          </button>
                        </div>
                        {definition && <p className="text-xs opacity-70">{definition.description}</p>}
                        {definition && definition.parameters.length > 0 && (
                          <div className="flex flex-wrap gap-2">
                            {definition.parameters.map((parameter) => {
                              const value = row.values[parameter.name];
                              const setValue = (next: string | boolean) =>
                                setErrorRows((previous) =>
                                  previous.map((item) =>
                                    item.id === row.id ? { ...item, values: { ...item.values, [parameter.name]: next } } : item
                                  )
                                );
                              if (parameter.type === 'flag') {
                                return (
                                  <label key={parameter.name} className="label cursor-pointer gap-2">
                                    <input type="checkbox" className="checkbox checkbox-sm" checked={Boolean(value)} onChange={(e) => setValue(e.target.checked)} />
                                    <span className="label-text text-xs">{parameter.label}</span>
                                  </label>
                                );
                              }
                              return (
                                <label key={parameter.name} className="form-control flex-1 min-w-40">
                                  <span className="label-text text-xs">
                                    {parameter.label}
                                    {parameter.unit && !parameter.choices ? ` (${parameter.unit})` : ''}
                                  </span>
                                  {parameter.choices ? (
                                    <select
                                      className="select select-bordered select-sm w-full"
                                      value={typeof value === 'string' ? value : ''}
                                      onChange={(e) => setValue(e.target.value)}
                                    >
                                      {parameter.choices.map((choice) => (
                                        <option key={choice} value={choice}>
                                          {choice}
                                        </option>
                                      ))}
                                    </select>
                                  ) : (
                                    <input
                                      type="number"
                                      step="any"
                                      min={parameter.min}
                                      max={parameter.max}
                                      className={`input input-bordered input-sm w-full${parameterProblem(parameter, value, definition.label) ? ' input-error' : ''}`}
                                      value={typeof value === 'string' ? value : ''}
                                      aria-invalid={parameterProblem(parameter, value, definition.label) !== null}
                                      onChange={(e) => setValue(e.target.value)}
                                    />
                                  )}
                                  {!parameter.choices && rangeText(parameter) && (
                                    <span className="text-xs opacity-60 mt-0.5">{rangeText(parameter)}</span>
                                  )}
                                </label>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                  <button
                    type="button"
                    className="btn btn-sm btn-outline self-start gap-1"
                    onClick={addError}
                    disabled={errorRows.length >= MAX_ERRORS}
                  >
                    <Plus size={14} /> Add error
                  </button>
                  {errorRows.length >= MAX_ERRORS && (
                    <p className="text-xs opacity-70">A flight can have at most {MAX_ERRORS} errors.</p>
                  )}
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                <label className="form-control flex-1 min-w-48">
                  <span className="label-text text-xs">Start time (your browser&apos;s time zone)</span>
                  <input
                    type="datetime-local"
                    className="input input-bordered input-sm w-full"
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                  />
                  {info.defaults.start_time_note && <span className="text-xs opacity-70 mt-1">{info.defaults.start_time_note}</span>}
                </label>
                <label className="form-control w-36">
                  <span className="label-text text-xs">Air speed (knots)</span>
                  <input
                    type="number"
                    min={MIN_AIR_SPEED}
                    max={MAX_AIR_SPEED}
                    step="any"
                    className="input input-bordered input-sm w-full"
                    value={airSpeed}
                    onChange={(e) => setAirSpeed(e.target.value)}
                  />
                </label>
              </div>

              {problem && <p className="text-sm text-warning">{problem}</p>}
              {createError && (
                <p className="text-sm text-error" role="alert">
                  {createError}
                </p>
              )}

              <div className="flex justify-end">
                <button type="submit" className="btn btn-primary btn-sm" disabled={problem !== null || creating || removing}>
                  {creating ? 'Creating…' : 'Create test flights'}
                </button>
              </div>
            </form>
          )}

          {created && (
            <div className="mt-3 rounded-box border border-success p-3 flex flex-col gap-2" role="status" aria-label="Created test flights">
              <p className="font-semibold text-success">The test flights were created.</p>
              {created.summary && <p className="text-sm">{created.summary}</p>}
              {created.notes.map((note) => (
                <p key={note} className="text-sm">
                  {note}
                </p>
              ))}
              {created.flights.map((flight) => (
                <div key={flight.contestant_id}>
                  <p className="font-semibold text-sm">
                    #{flight.contestant_number} {flight.name}
                  </p>
                  <ul className="list-disc ml-5 text-sm">
                    {(flight.summary ?? []).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                    {flight.notes.map((line) => (
                      <li key={line} className="opacity-70">
                        {line}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}

          {info && (
            <div className="mt-4">
              <h4 className="font-semibold mb-1">Existing test flights</h4>
              {flights.length === 0 ? (
                <p className="text-sm opacity-70">There are no test flights in this task.</p>
              ) : (
                <>
                  <ul className="text-sm flex flex-col gap-1" aria-label="Existing test flights">
                    {flights.map((flight) => (
                      <li key={flight.contestant_id}>
                        <div className="flex justify-between gap-2">
                          <span>
                            #{flight.contestant_number} {flight.name}
                          </span>
                          <span className={flight.state === 'failed' ? 'text-error font-semibold' : 'opacity-80'}>
                            {stateLabel(flight.state, flight.score)}
                          </span>
                        </div>
                        {flight.state === 'failed' && flight.failure && (
                          <p className="text-error text-xs" role="alert">
                            {flight.failure}
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                  {removeError && (
                    <p className="text-sm text-error mt-1" role="alert">
                      {removeError}
                    </p>
                  )}
                  {confirmingRemove ? (
                    <div className="flex items-center gap-2 mt-2">
                      <span className="text-sm">Remove all test flights of this task, with their scores?</span>
                      <button type="button" className="btn btn-error btn-sm" disabled={removing || creating} onClick={handleRemove}>
                        {removing ? 'Removing…' : 'Yes, remove'}
                      </button>
                      <button type="button" className="btn btn-ghost btn-sm" disabled={removing} onClick={() => setConfirmingRemove(false)}>
                        Keep them
                      </button>
                    </div>
                  ) : (
                    <button type="button" className="btn btn-outline btn-error btn-sm mt-2" onClick={() => setConfirmingRemove(true)}>
                      Remove test flights
                    </button>
                  )}
                </>
              )}
            </div>
          )}
        </div>
        <form method="dialog" className="modal-backdrop">
          <button>close</button>
        </form>
      </dialog>
    );
  }
);

TestFlightsModal.displayName = 'TestFlightsModal';

export default TestFlightsModal;
