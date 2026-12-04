// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot, Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import EditPointView from './EditPointView';
import type { RoutePoint } from '../../../types';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

const point = (id: string, width: number): RoutePoint =>
  ({ id, name: id, lat: 60, lng: 11, type: 'tp', width, isTiming: true, isPassing: true, segmentType: 'straight' }) as RoutePoint;

describe('EditPointView width', () => {
  let container: HTMLDivElement;
  let root: Root;
  const render = (p: RoutePoint, updatePoint = vi.fn()) =>
    act(() => root.render(<EditPointView point={p} updatePoint={updatePoint} deletePoint={vi.fn()} moveOrder={vi.fn()} onClose={vi.fn()} />));
  const widthInput = () => container.querySelector('input[type="number"]') as HTMLInputElement;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('shows the new width when the open point is changed from elsewhere', () => {
    render(point('a', 1852));
    expect(widthInput().value).toBe('1.00');
    render(point('a', 1852 * 2.5));
    expect(widthInput().value).toBe('2.50');
  });

  it('shows the width of another point', () => {
    render(point('a', 1852));
    render(point('b', 926));
    expect(widthInput().value).toBe('0.50');
  });

  it('does not rewrite what is being typed', () => {
    const updatePoint = vi.fn();
    render(point('a', 1852), updatePoint);
    const input = widthInput();
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, '1.5');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(updatePoint).toHaveBeenCalledWith('width', 2778);
    render(point('a', 2778), updatePoint);
    expect(widthInput().value).toBe('1.5');
  });
});
