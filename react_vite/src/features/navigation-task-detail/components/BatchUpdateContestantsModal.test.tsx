// @vitest-environment jsdom
import React, { act, createRef } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import BatchUpdateContestantsModal, { BatchUpdateContestantsModalHandle } from './BatchUpdateContestantsModal';

const api = vi.hoisted(() => ({ batchUpdateContestants: vi.fn() }));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const contestants: any[] = [
  { pk: 1, contestant_number: 1, team: { crew: { member1: { first_name: 'Ann', last_name: 'One' } } } },
  { pk: 2, contestant_number: 2, team: { crew: { member1: { first_name: 'Bob', last_name: 'Two' } } } },
];

describe('BatchUpdateContestantsModal', () => {
  it('names the flights the server skipped, with the reason', async () => {
    api.batchUpdateContestants.mockResolvedValue({
      updated: 1,
      skipped: [{ id: 2, label: '#2 Bob Two', reason: 'the flight has started, or has a track or a score' }],
    });
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <BatchUpdateContestantsModal contestId={1} navigationTaskId={2} contestants={contestants} onUpdated={() => {}} />,
      );
    });
    const click = async (el: Element) =>
      act(async () => {
        (el as HTMLElement).click();
      });
    const boxes = container.querySelectorAll('input[type=checkbox]');
    await click(boxes[0]); // select all
    await click(boxes[boxes.length - 1]); // shift times
    await act(async () => {
      container.querySelector('form.flex')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    const skipped = container.querySelector('[data-testid="batch-skipped"]');
    expect(skipped?.textContent).toContain('#2 Bob Two');
    expect(skipped?.textContent).toContain('has started');
    act(() => root.unmount());
  });

  it('shows the notes of the server beside the result', async () => {
    api.batchUpdateContestants.mockResolvedValue({
      updated: 2,
      skipped: [],
      notes: ['The task has no route to work out a flight time from, so the finish times were not recalculated.'],
    });
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <BatchUpdateContestantsModal contestId={1} navigationTaskId={2} contestants={contestants} onUpdated={() => {}} />,
      );
    });
    const boxes = container.querySelectorAll('input[type=checkbox]');
    await act(async () => {
      (boxes[0] as HTMLElement).click();
    });
    await act(async () => {
      (boxes[boxes.length - 1] as HTMLElement).click();
    });
    await act(async () => {
      container.querySelector('form.flex')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    expect(container.querySelector('[data-testid="batch-notes"]')?.textContent).toContain('finish times were not recalculated');
    act(() => root.unmount());
  });

  it('opens as new each time: no ticks, default values and no earlier result', async () => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    api.batchUpdateContestants.mockResolvedValue({
      updated: 1,
      skipped: [{ id: 2, label: '#2 Bob Two', reason: 'the flight has started, or has a track or a score' }],
    });
    const handle = createRef<BatchUpdateContestantsModalHandle>();
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <BatchUpdateContestantsModal ref={handle} contestId={1} navigationTaskId={2} contestants={contestants} onUpdated={() => {}} />,
      );
    });
    await act(async () => handle.current!.open());
    const boxes = () => Array.from(container.querySelectorAll<HTMLInputElement>('input[type=checkbox]'));
    await act(async () => boxes()[0].click()); // select all
    await act(async () => boxes()[boxes().length - 2].click()); // update wind
    await act(async () => {
      container.querySelector('form.flex')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    expect(container.textContent).toContain('Updated 1 of 2 selected contestant(s).');
    expect(container.querySelector('[data-testid="batch-skipped"]')).not.toBeNull();

    await act(async () => handle.current!.open());

    expect(container.textContent).not.toContain('Updated 1 of 2');
    expect(container.querySelector('[data-testid="batch-skipped"]')).toBeNull();
    expect(boxes().every((box) => !box.checked)).toBe(true);
    expect(container.querySelector('input[placeholder="e.g. 8"]')).toBeNull(); // the wind fields are closed again
    expect(container.textContent).toContain('Update 0 contestant(s)');
    act(() => root.unmount());
  });
});
