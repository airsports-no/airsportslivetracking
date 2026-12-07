// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import BatchUpdateContestantsModal from './BatchUpdateContestantsModal';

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
});
