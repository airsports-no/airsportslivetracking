// @vitest-environment jsdom
import React, { act, createRef } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import UpdateTaskDetailsModal from './UpdateTaskDetailsModal';
import { NavigationTaskDetail } from '../types';

const api = vi.hoisted(() => ({
  updateNavigationTaskDetails: vi.fn(),
}));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const task = (overrides: Partial<NavigationTaskDetail> = {}) =>
  ({
    pk: 7,
    name: 'Pinecone precision',
    start_time: '2026-12-27T06:00:00Z',
    finish_time: '2026-12-27T18:00:00Z',
    wind_speed: 0,
    wind_direction: 0,
    display_secrets: true,
    allow_self_management: false,
    allow_observation_registration: false,
    simulator_policy: 'not_allowed',
    show_live_score_in_app: true,
    calculation_delay_minutes: 0,
    notify_managers_on_start: false,
    notify_managers_on_finish: false,
    task_subtype: null,
    task_config: null,
    ...overrides,
  }) as unknown as NavigationTaskDetail;

describe('UpdateTaskDetailsModal', () => {
  let container: HTMLDivElement;
  let root: Root;
  const onUpdated = vi.fn();

  beforeEach(() => {
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.removeAttribute('open');
    };
    api.updateNavigationTaskDetails.mockReset().mockResolvedValue({});
    onUpdated.mockReset();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const render = (detail: NavigationTaskDetail) => {
    const ref = createRef<HTMLDialogElement>();
    act(() => {
      root.render(<UpdateTaskDetailsModal ref={ref} contestId={3} navigationTaskId={7} task={detail} onUpdated={onUpdated} />);
    });
  };

  const displaySecretsCheckbox = () => {
    const label = Array.from(container.querySelectorAll('label')).find((l) => l.textContent?.includes('Display secrets'));
    return label?.querySelector('input[type="checkbox"]') as HTMLInputElement | null;
  };

  const save = async () => {
    const form = container.querySelector('form.flex') as HTMLFormElement;
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
  };

  it('shows the task’s display secrets setting', () => {
    render(task({ display_secrets: false }));

    expect(displaySecretsCheckbox()).not.toBeNull();
    expect(displaySecretsCheckbox()!.checked).toBe(false);
  });

  it('sends the changed display secrets setting to the API', async () => {
    render(task({ display_secrets: true }));

    act(() => {
      displaySecretsCheckbox()!.click();
    });
    await save();

    expect(api.updateNavigationTaskDetails).toHaveBeenCalledTimes(1);
    expect(api.updateNavigationTaskDetails.mock.calls[0][0]).toBe(3);
    expect(api.updateNavigationTaskDetails.mock.calls[0][1]).toBe(7);
    expect(api.updateNavigationTaskDetails.mock.calls[0][2]).toMatchObject({ display_secrets: false });
    expect(onUpdated).toHaveBeenCalled();
  });

  it('leaves display secrets out of the request when it was not changed', async () => {
    render(task({ display_secrets: false }));

    const name = container.querySelector('input[type="text"]') as HTMLInputElement;
    act(() => {
      const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setValue.call(name, 'Renamed');
      name.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await save();

    expect(api.updateNavigationTaskDetails).toHaveBeenCalledTimes(1);
    const payload = api.updateNavigationTaskDetails.mock.calls[0][2];
    expect(payload).toMatchObject({ name: 'Renamed' });
    expect(payload).not.toHaveProperty('display_secrets');
  });

  it('forgets an abandoned change when the dialog is closed without saving', async () => {
    render(task({ display_secrets: true }));

    act(() => {
      displaySecretsCheckbox()!.click();
    });
    expect(displaySecretsCheckbox()!.checked).toBe(false);
    // Closed with the X, Escape or the backdrop: the dialog's close event
    act(() => {
      container.querySelector('dialog')!.dispatchEvent(new Event('close'));
    });
    expect(displaySecretsCheckbox()!.checked).toBe(true);

    await save();

    expect(api.updateNavigationTaskDetails).toHaveBeenCalledTimes(1);
    expect(api.updateNavigationTaskDetails.mock.calls[0][2]).not.toHaveProperty('display_secrets');
  });
  const calculationDelayInput = () => {
    const label = Array.from(container.querySelectorAll('label')).find((l) => l.textContent?.includes('Calculation delay (minutes)'));
    return label?.querySelector('input[type="number"]') as HTMLInputElement | null;
  };

  const typeInto = (input: HTMLInputElement, value: string) => {
    act(() => {
      const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setValue.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  };

  it('shows the task’s calculation delay and sends a changed one', async () => {
    render(task({ calculation_delay_minutes: 5 }));

    expect(calculationDelayInput()!.value).toBe('5');
    expect(calculationDelayInput()!.disabled).toBe(false);
    typeInto(calculationDelayInput()!, '20');
    await save();

    expect(api.updateNavigationTaskDetails).toHaveBeenCalledTimes(1);
    expect(api.updateNavigationTaskDetails.mock.calls[0][2]).toMatchObject({ calculation_delay_minutes: 20 });
  });

  it('locks the calculation delay while flights are tracked, and still saves the rest', async () => {
    render(task({ calculation_delay_minutes: 5, calculation_delay_locked: true }));

    expect(calculationDelayInput()!.disabled).toBe(true);
    expect(container.textContent).toContain('Flights are being tracked now, so the delay cannot be changed');
    await save();

    expect(api.updateNavigationTaskDetails).toHaveBeenCalledTimes(1);
    expect(api.updateNavigationTaskDetails.mock.calls[0][2]).not.toHaveProperty('calculation_delay_minutes');
  });

  it('leaves the calculation delay out of the request when it was not changed', async () => {
    render(task({ calculation_delay_minutes: 5 }));

    await save();

    expect(api.updateNavigationTaskDetails.mock.calls[0][2]).not.toHaveProperty('calculation_delay_minutes');
  });

  it('refuses a negative or empty calculation delay', async () => {
    render(task());

    typeInto(calculationDelayInput()!, '-1');
    await save();
    typeInto(calculationDelayInput()!, '');
    await save();

    expect(api.updateNavigationTaskDetails).not.toHaveBeenCalled();
    expect(container.textContent).toContain('The calculation delay must be 0 or more minutes.');
  });

  it('lets the long live feedback label wrap instead of running off the edge', () => {
    render(task());

    const label = Array.from(container.querySelectorAll('label')).find((l) => l.textContent?.includes('Show live feedback'));
    expect(label!.className).toContain('whitespace-normal');
  });
});
