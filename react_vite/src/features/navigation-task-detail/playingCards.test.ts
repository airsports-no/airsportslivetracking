import { describe, expect, it } from 'vitest';
import { firstGateWithoutCard, handValueText } from './playingCards';

const gates = ['Start', 'WP 2', 'WP 3', 'Finish'];

describe('the playing cards window', () => {
  it('starts at the first gate without a card, whatever order the gates were flown in', () => {
    expect(firstGateWithoutCard(gates, [])).toBe(0);
    expect(firstGateWithoutCard(gates, [{ waypoint_name: 'Start' }, { waypoint_name: 'WP 3' }])).toBe(1);
    expect(firstGateWithoutCard(gates, [{ waypoint_name: 'WP 2' }, { waypoint_name: 'Start' }])).toBe(2);
  });

  it('finds no gate when every gate has a card', () => {
    expect(firstGateWithoutCard(gates, gates.map((name) => ({ waypoint_name: name })))).toBe(-1);
  });

  it('gives the value of the hand in points out of 1000, not as a percentage', () => {
    const text = handValueText('Pair', '130.42');
    expect(text).toBe('Current hand: Pair, worth 130 points (a royal flush is worth 1000)');
    expect(text).not.toContain('%');
  });
});
