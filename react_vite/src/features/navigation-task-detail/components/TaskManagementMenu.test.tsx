// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TaskManagementMenu from './TaskManagementMenu';
import { CLEAR_CONTESTANTS_CONFIRMATION, DELETE_ALL_CONTESTANTS_CONFIRMATION } from '../clearContestantsText';

const clearContestants = vi.hoisted(() => vi.fn());
vi.mock('../api', async (importOriginal) => ({ ...(await importOriginal<object>()), clearContestants }));

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const task: any = {
  name: 'Task',
  contestant_set: [],
  editable_route: null,
  allow_self_management: false,
  wind_speed: 0,
  wind_direction: 0,
  minutes_to_starting_point: 5,
};

const button = (container: HTMLElement, text: string) =>
  Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.trim() === text)!;

describe('TaskManagementMenu: Clear contestants', () => {
  let container: HTMLDivElement;
  let root: Root;
  const confirm = vi.fn();

  beforeEach(async () => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    confirm.mockReset().mockReturnValue(true);
    vi.stubGlobal('confirm', confirm);
    clearContestants.mockReset();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => {
      root.render(
        <MemoryRouter>
          <TaskManagementMenu contestId={1} navigationTaskId={2} task={task} onRefresh={() => {}} />
        </MemoryRouter>,
      );
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  it('says before confirming that flown flights are kept, and lists the kept flights after', async () => {
    clearContestants.mockResolvedValue({
      deleted: 9,
      kept: [{ id: 1, label: '#1 Skipper Slipstream', reason: 'the flight has started, or has a track or a score' }],
    });
    await act(async () => button(container, 'Clear contestants').click());

    expect(confirm).toHaveBeenCalledWith(CLEAR_CONTESTANTS_CONFIRMATION);
    expect(CLEAR_CONTESTANTS_CONFIRMATION).toContain('have not flown');
    expect(CLEAR_CONTESTANTS_CONFIRMATION).toContain('are kept');
    expect(clearContestants).toHaveBeenCalledWith(1, 2, false);
    const kept = container.querySelector('[data-testid="clear-kept"]');
    expect(kept?.textContent).toContain('#1 Skipper Slipstream: the flight has started');
    expect(container.textContent).toContain('Removed 9 contestant(s). Kept 1 flight(s)');
  });

  it('deletes flown flights only through the separate choice, with its own warning', async () => {
    clearContestants.mockResolvedValue({ deleted: 10, kept: [] });
    await act(async () => button(container, 'Delete all contestants, flown ones too…').click());

    expect(confirm).toHaveBeenCalledWith(DELETE_ALL_CONTESTANTS_CONFIRMATION);
    expect(DELETE_ALL_CONTESTANTS_CONFIRMATION).toContain('cannot be undone');
    expect(clearContestants).toHaveBeenCalledWith(1, 2, true);
  });

  it('does nothing when the organiser does not confirm', async () => {
    confirm.mockReturnValue(false);
    await act(async () => button(container, 'Clear contestants').click());
    expect(clearContestants).not.toHaveBeenCalled();
  });
});
