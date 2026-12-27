// @vitest-environment jsdom
import React, { act, createRef } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TestFlightsModal, { TestFlightsModalHandle } from './TestFlightsModal';

const api = vi.hoisted(() => ({
  fetchTestFlights: vi.fn(),
  createTestFlights: vi.fn(),
  removeTestFlights: vi.fn(),
}));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const info = (overrides: Record<string, unknown> = {}) => ({
  family: 'gate_timed',
  errors: [
    {
      key: 'time_offset',
      label: 'Late or early at a gate',
      description: 'Crosses the gate late.',
      parameters: [
        { name: 'gate', label: 'Gate', type: 'gate', default: 'SP', choices: ['SP', 'TP1'] },
        { name: 'seconds', label: 'Seconds late', type: 'seconds', default: 30, unit: 's', min: -300, max: 300 },
      ],
    },
  ],
  gates: { timed: ['SP'], gates: ['SP'], points: [] },
  defaults: { start_time: '2026-05-01T08:00:00Z', start_time_note: 'Moved to the past.', air_speed: 70 },
  flights: [],
  ...overrides,
});

describe('TestFlightsModal', () => {
  let container: HTMLDivElement;
  let root: Root;
  const handle = createRef<TestFlightsModalHandle>();
  const onChanged = vi.fn();

  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.removeAttribute('open');
    };
    api.fetchTestFlights.mockReset().mockResolvedValue(info());
    api.createTestFlights.mockReset().mockResolvedValue({
      summary: 'One test flight was made, with the starting point at 10:00 on 1 May 2026 (Europe/Oslo).',
      seed: 1,
      start_time: '2026-05-01T08:00:00Z',
      air_speed: 70,
      notes: ['The start time was moved.'],
      flights: [{ kind: 'perfect', contestant_id: 5, contestant_number: 99, name: 'Test Perfect', choices: ['Task type: legacy_precision', 'Seed: 1'], summary: ['Flies the task without errors.'], notes: ['A note'] }],
      status: [{ kind: 'perfect', contestant_id: 5, contestant_number: 99, name: 'Test Perfect', state: 'queued', score: null }],
    });
    api.removeTestFlights.mockReset().mockResolvedValue({ deleted: 1 });
    onChanged.mockReset();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => root.render(<TestFlightsModal ref={handle} contestId={7} navigationTaskId={9} onChanged={onChanged} />));
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const open = async () => {
    await act(async () => {
      handle.current!.open();
    });
  };
  const button = (text: string) =>
    Array.from(container.querySelectorAll('button')).find((element) => element.textContent?.trim().startsWith(text))!;
  const checkbox = (label: string) =>
    Array.from(container.querySelectorAll('label'))
      .find((element) => element.textContent?.includes(label))!
      .querySelector('input') as HTMLInputElement;
  const click = async (element: HTMLElement) => {
    await act(async () => {
      element.click();
    });
  };

  it('shows the notice and the loaded defaults', async () => {
    await open();
    expect(api.fetchTestFlights).toHaveBeenCalledWith(7, 9);
    expect(container.textContent).toContain('scored like any other contestant');
    expect(container.textContent).toContain('replaces the existing ones');
    expect(container.textContent).toContain('Moved to the past.');
    expect((container.querySelector('input[type="number"]') as HTMLInputElement).value).toBe('70');
  });

  it('shows why loading failed', async () => {
    api.fetchTestFlights.mockRejectedValue(new Error('Failed to load the test flights: nope'));
    await open();
    expect(container.textContent).toContain('nope');
  });

  it('lists the errors of the task with their description when the flight with errors is ticked', async () => {
    await open();
    await click(checkbox('A flight with errors'));
    expect(container.querySelectorAll('[data-testid="error-row"]')).toHaveLength(1);
    expect(container.textContent).toContain('Late or early at a gate');
    expect(container.textContent).toContain('Crosses the gate late.');
    const seconds = Array.from(container.querySelectorAll<HTMLInputElement>('input[type="number"]'))[0];
    expect(seconds.value).toBe('30');
  });

  it('disables the flight with errors when the task has none, and says so', async () => {
    api.fetchTestFlights.mockResolvedValue(info({ errors: [] }));
    await open();
    expect(checkbox('A flight with errors').disabled).toBe(true);
    expect(container.textContent).toContain('no errors to choose from');
  });

  it('will not create anything when no flight is ticked', async () => {
    await open();
    await click(checkbox('A flight without errors'));
    expect((button('Create test flights') as HTMLButtonElement).disabled).toBe(true);
  });

  it('posts the chosen flights and shows what was created', async () => {
    await open();
    await click(checkbox('A flight with errors'));
    await click(button('Create test flights'));
    expect(api.createTestFlights).toHaveBeenCalledWith(7, 9, {
      perfect: true,
      with_errors: true,
      errors: [{ key: 'time_offset', gate: 'SP', seconds: 30 }],
      start_time: expect.any(String),
      air_speed: 70,
    });
    expect(container.textContent).toContain('One test flight was made, with the starting point at 10:00 on 1 May 2026 (Europe/Oslo).');
    expect(container.textContent).toContain('Flies the task without errors.');
    // The technical details of the generated flight are not for the organiser
    expect(container.textContent).not.toContain('legacy_precision');
    expect(container.textContent).not.toContain('Seed');
    expect(container.textContent).toContain('The start time was moved.');
    expect(container.textContent).toContain('Waiting to be scored');
    expect(onChanged).toHaveBeenCalled();
  });

  it('shows the detail of a refused request', async () => {
    api.createTestFlights.mockRejectedValue(new Error('Choose at least one error.'));
    await open();
    await click(button('Create test flights'));
    expect(container.textContent).toContain('Choose at least one error.');
  });

  it('removes the existing flights only after a confirmation', async () => {
    api.fetchTestFlights.mockResolvedValue(
      info({ flights: [{ kind: 'perfect', contestant_id: 5, contestant_number: 99, name: 'Test Perfect', state: 'scored', score: 0 }] })
    );
    await open();
    expect(container.textContent).toContain('Scored: 0');
    await click(button('Remove test flights'));
    expect(api.removeTestFlights).not.toHaveBeenCalled();
    await click(button('Yes, remove'));
    expect(api.removeTestFlights).toHaveBeenCalledWith(7, 9);
    expect(onChanged).toHaveBeenCalled();
    expect(container.textContent).toContain('There are no test flights');
  });

  const failedFlight = {
    kind: 'perfect',
    contestant_id: 5,
    contestant_number: 99,
    name: 'Test Perfect',
    state: 'failed',
    score: null,
    failure: 'The flight could not be scored (boom). Make it again.',
  };

  it('shows a failed flight with its failure and keeps removal available', async () => {
    api.fetchTestFlights.mockResolvedValue(info({ flights: [failedFlight] }));
    await open();
    expect(container.textContent).toContain('Could not be scored');
    expect(container.textContent).toContain('The flight could not be scored (boom)');
    expect(button('Remove test flights')).toBeTruthy();
  });

  it('stops refreshing when every flight is scored or failed', async () => {
    vi.useFakeTimers();
    try {
      api.fetchTestFlights.mockResolvedValue(info({ flights: [failedFlight] }));
      await open();
      const calls = api.fetchTestFlights.mock.calls.length;
      await act(async () => {
        vi.advanceTimersByTime(20000);
      });
      expect(api.fetchTestFlights.mock.calls.length).toBe(calls);
      api.fetchTestFlights.mockResolvedValue(info({ flights: [{ ...failedFlight, state: 'queued', failure: null }] }));
      await act(async () => {
        await Promise.resolve();
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not start a status poll while the previous one is still waiting for its answer', async () => {
    vi.useFakeTimers();
    try {
      const queued = { ...failedFlight, state: 'queued', failure: null };
      api.fetchTestFlights.mockResolvedValue(info({ flights: [queued] }));
      await open();
      const calls = api.fetchTestFlights.mock.calls.length;
      let answer: (value: unknown) => void = () => undefined;
      api.fetchTestFlights.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
      await act(async () => {
        vi.advanceTimersByTime(4000);
      });
      expect(api.fetchTestFlights.mock.calls.length).toBe(calls + 1);
      await act(async () => {
        vi.advanceTimersByTime(12000);
      });
      expect(api.fetchTestFlights.mock.calls.length).toBe(calls + 1);
      await act(async () => {
        answer(info({ flights: [queued] }));
      });
      await act(async () => {
        vi.advanceTimersByTime(4000);
      });
      expect(api.fetchTestFlights.mock.calls.length).toBe(calls + 2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows the detail of a 503 and reloads the flights that were made', async () => {
    api.createTestFlights.mockRejectedValue(new Error('The flights were made but could not be queued.'));
    await open();
    api.fetchTestFlights.mockResolvedValue(info({ flights: [failedFlight] }));
    await click(button('Create test flights'));
    expect(container.textContent).toContain('could not be queued');
    expect(container.textContent).toContain('Could not be scored');
    expect(onChanged).toHaveBeenCalled();
  });

  const type = (input: HTMLInputElement, value: string) =>
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });

  it('shows the range and blocks a value outside it, with the reason', async () => {
    await open();
    await click(checkbox('A flight with errors'));
    expect(container.textContent).toContain('-300 to 300 s');
    const seconds = container.querySelectorAll<HTMLInputElement>('input[type="number"]')[0];
    expect(seconds.min).toBe('-300');
    expect(seconds.max).toBe('300');
    type(seconds, '999');
    expect(seconds.getAttribute('aria-invalid')).toBe('true');
    expect((button('Create test flights') as HTMLButtonElement).disabled).toBe(true);
    expect(container.textContent).toContain('"Seconds late" of "Late or early at a gate" must be -300 to 300 s.');
    type(seconds, '10');
    expect((button('Create test flights') as HTMLButtonElement).disabled).toBe(false);
  });

  it('stops adding errors at 20 and says so', async () => {
    await open();
    await click(checkbox('A flight with errors'));
    for (let i = 0; i < 19; i++) await click(button('Add error'));
    expect(container.querySelectorAll('[data-testid="error-row"]')).toHaveLength(20);
    expect((button('Add error') as HTMLButtonElement).disabled).toBe(true);
    expect(container.textContent).toContain('at most 20 errors');
  });
});
