// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { textLabel } from './textLabel';

describe('textLabel', () => {
  it('shows the text as it is', () => {
    expect(textLabel('TP 1 10:15:00').textContent).toBe('TP 1 10:15:00');
  });

  it('never turns markup in a name into elements', () => {
    const label = textLabel('<img src=x onerror=alert(1)><b>TP</b>');
    expect(label.children.length).toBe(0);
    expect(label.textContent).toBe('<img src=x onerror=alert(1)><b>TP</b>');
    expect(label.innerHTML).not.toContain('<img');
  });
});
