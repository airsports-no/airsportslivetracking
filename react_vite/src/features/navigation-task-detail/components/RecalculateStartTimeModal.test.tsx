// @vitest-environment jsdom
import React, { act, createRef } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import RecalculateStartTimeModal from './RecalculateStartTimeModal';
import { currentStartingPointValue } from '../utils';

const api = vi.hoisted(() => ({ recalculateWithStartTime: vi.fn() }));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

// A local wall-clock time, as the datetime-local field shows it, whatever the time zone of the test run
const takeoff = new Date(2026, 11, 27, 6, 20, 30);

describe('currentStartingPointValue', () => {
  it('adds the minutes to the starting point to the take-off time, in local time with seconds', () => {
    expect(currentStartingPointValue(takeoff.toISOString(), 5)).toBe('2026-12-27T06:25:30');
  });

  it('is empty for a take-off time it cannot read', () => {
    expect(currentStartingPointValue('', 5)).toBe('');
  });
});

describe('RecalculateStartTimeModal', () => {
  let container: HTMLDivElement;
  let root: Root;
  const ref = createRef<HTMLDialogElement>();
  const onRecalculated = vi.fn();

  const render = (takeoffTime: string, minutesToStartingPoint = 5) =>
    act(() =>
      root.render(
        <RecalculateStartTimeModal
          ref={ref}
          contestId={7}
          navigationTaskId={9}
          contestantId={11}
          takeoffTime={takeoffTime}
          minutesToStartingPoint={minutesToStartingPoint}
          onRecalculated={onRecalculated}
        />
      )
    );
  const field = () => container.querySelector<HTMLInputElement>('input[type="datetime-local"]')!;
  const submit = () => container.querySelector<HTMLButtonElement>('button[type="submit"]')!;

  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.removeAttribute('open');
      this.dispatchEvent(new Event('close'));
    };
    api.recalculateWithStartTime.mockReset().mockResolvedValue({ id: 12 });
    onRecalculated.mockReset();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    render(takeoff.toISOString());
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("opens with the flight's own starting-point time, so Recalculate works without typing", async () => {
    act(() => ref.current!.showModal());

    // jsdom writes the value back with milliseconds
    expect(field().value).toMatch(/^2026-12-27T06:25:30/);
    expect(submit().disabled).toBe(false);
    await act(async () => submit().click());

    const startingPoint = new Date(takeoff.getTime() + 5 * 60_000).toISOString();
    expect(api.recalculateWithStartTime).toHaveBeenCalledWith(7, 9, 11, startingPoint);
    expect(onRecalculated).toHaveBeenCalled();
  });

  it('follows the flight when its take-off time changes', () => {
    render(new Date(takeoff.getTime() + 60 * 60_000).toISOString());

    expect(field().value).toMatch(/^2026-12-27T07:25:30/);
  });

  const type = (value: string) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    act(() => {
      setter.call(field(), value);
      field().dispatchEvent(new Event('input', { bubbles: true }));
    });
  };

  it('sends a changed time as typed, in browser time', async () => {
    act(() => ref.current!.showModal());
    type('2026-12-27T07:00:00');
    await act(async () => submit().click());

    expect(api.recalculateWithStartTime).toHaveBeenCalledWith(7, 9, 11, new Date(2026, 11, 27, 7, 0, 0).toISOString());
  });

  it('sends the unchanged time to the millisecond (fractional minutes to the starting point)', async () => {
    render(takeoff.toISOString(), 5.0125);
    act(() => ref.current!.showModal());
    await act(async () => submit().click());

    expect(api.recalculateWithStartTime).toHaveBeenCalledWith(7, 9, 11, new Date(takeoff.getTime() + 300_750).toISOString());
  });

  describe('in the hour repeated when daylight saving time ends', () => {
    beforeAll(() => {
      vi.stubEnv('TZ', 'Europe/Oslo');
    });
    afterAll(() => {
      vi.unstubAllEnvs();
    });

    it('sends the exact instant, not the first 02:30 of the night', async () => {
      // Starting point 01:30 UTC: 02:30 CET, the second 02:30 in Oslo that night (the first is 00:30 UTC, CEST)
      render('2026-10-25T01:25:00.000Z', 5);
      act(() => ref.current!.showModal());
      expect(field().value).toMatch(/^2026-10-25T02:30/);
      await act(async () => submit().click());

      expect(api.recalculateWithStartTime).toHaveBeenCalledWith(7, 9, 11, '2026-10-25T01:30:00.000Z');
    });
  });
});
