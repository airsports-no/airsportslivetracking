import { describe, expect, it } from 'vitest';
import type { Mode, SelectionType } from '../../types';
import { selectPointByClick } from './pointSelection';

// The editor's state as React applies it: the setters of one event in the order they were called, the last one winning.
const recorder = () => {
  const state: { mode: Mode; selectedId: string | null; selectionType: SelectionType | null } = {
    mode: 'view',
    selectedId: null,
    selectionType: null,
  };
  const calls: string[] = [];
  return {
    state,
    calls,
    setters: {
      setMode: (mode: Mode) => { calls.push('mode'); state.mode = mode; },
      setSelectedId: (id: string | null) => { calls.push('id'); state.selectedId = id; },
      setSelectionType: (type: SelectionType | null) => { calls.push('type'); state.selectionType = type; },
    },
  };
};

describe('selectPointByClick', () => {
  it('selects the point and returns to select mode', () => {
    const { state, setters } = recorder();
    state.mode = 'add_point';
    selectPointByClick(setters, 'p1', 'point');
    expect(state).toEqual({ mode: 'view', selectedId: 'p1', selectionType: 'point' });
  });

  it('sets the mode before the selection, because the selection can start a step that sets the mode', () => {
    const { calls, setters } = recorder();
    selectPointByClick(setters, 'p1', 'standalone_point');
    expect(calls).toEqual(['mode', 'id', 'type']);
  });

  it('leaves the mode that a step started by the selection set (the first click on an unknown-leg point)', () => {
    // Choosing the waypoint to be the unknown-leg point converts it from inside setSelectionType and starts the extension
    // waypoints: the mode is add_point. The click used to set the mode to view after that, which swallowed the first map
    // click for the extension waypoint.
    const { state, setters } = recorder();
    const withStep = {
      ...setters,
      setSelectionType: (type: SelectionType | null) => {
        setters.setSelectionType(type);
        setters.setMode('add_point');
        setters.setSelectionType('wizard');
      },
    };
    selectPointByClick(withStep, 'p1', 'point');
    expect(state.mode).toBe('add_point');
    expect(state.selectionType).toBe('wizard');
  });

  it('does not touch the mode when the step keeps it', () => {
    const { state, calls, setters } = recorder();
    state.mode = 'add_point';
    selectPointByClick(setters, 'p1', 'point', true);
    expect(calls).toEqual(['id', 'type']);
    expect(state.mode).toBe('add_point');
  });
});
