// @vitest-environment jsdom
import React, { act, createRef } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PlayingCardsModal, { PlayingCardsModalHandle } from './PlayingCardsModal';
import { ContestantRow } from '../types';

const api = vi.hoisted(() => ({
  fetchPlayingCards: vi.fn(),
  assignPlayingCard: vi.fn(),
  removePlayingCard: vi.fn(),
}));
vi.mock('../api', () => api);

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const contestant = {
  pk: 3,
  contestant_number: 1,
  compiled_effective_route_payload: { waypoint_names: ['Start', 'WP 2', 'Finish'] },
} as unknown as ContestantRow;

const hand = {
  cards: [
    { id: 11, card: 'As', waypoint_name: 'Start', waypoint_index: 0 },
    { id: 12, card: 'Kh', waypoint_name: 'WP 2', waypoint_index: 1 },
    { id: 13, card: 'Qd', waypoint_name: 'Finish', waypoint_index: 2 },
  ],
  current_relative_score: '130.42',
  current_hand: 'High Card',
};

describe('PlayingCardsModal', () => {
  let container: HTMLDivElement;
  let root: Root;
  const handle = createRef<PlayingCardsModalHandle>();

  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
      this.removeAttribute('open');
    };
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    api.fetchPlayingCards.mockReset().mockResolvedValue(hand);
    api.removePlayingCard.mockReset().mockResolvedValue(undefined);
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    act(() =>
      root.render(
        <PlayingCardsModal ref={handle} contestId={7} navigationTaskId={9} contestant={contestant} canManage onChanged={() => {}} />
      )
    );
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.restoreAllMocks();
  });

  const options = (): HTMLOptionElement[] => Array.from(container.querySelector('select')?.options ?? []);

  it('frees the gate of a removed card even when the reload fails', async () => {
    await act(async () => handle.current!.open());
    expect(options().every((option) => option.disabled)).toBe(true);
    expect(container.textContent).toContain('Every gate has a card');

    api.fetchPlayingCards.mockRejectedValueOnce(new Error('Network down'));
    const remove = Array.from(container.querySelectorAll('button')).filter((b) => b.textContent === 'Remove')[1];
    await act(async () => remove.click());

    expect(container.textContent).toContain('Network down');
    expect(Array.from(container.querySelectorAll('tbody tr')).map((row) => row.textContent)).not.toContainEqual(expect.stringContaining('King of hearts'));
    const wp2 = options().find((option) => option.value === '1')!;
    expect(wp2.disabled).toBe(false);
    expect(wp2.textContent).toBe('WP 2');
  });

  it('shows the value of the hand in points, not as a percentage', async () => {
    await act(async () => handle.current!.open());
    expect(container.textContent).toContain('worth 130 points');
    expect(container.textContent).not.toContain('%');
  });
});
