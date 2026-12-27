import { describe, expect, it } from 'vitest';
import { cardsDealtBy } from './dealtCards';

const hand = [
    { card: 'as', waypoint: 'TP2', time: '2026-12-27T10:20:00Z' },
    { card: 'kh', waypoint: 'SP', time: '2026-12-27T10:00:00Z' },
    { card: 'qd', waypoint: 'TP1', time: '2026-12-27T10:10:00Z' },
];

describe('cardsDealtBy', () => {
    it('shows no cards before take-off in a replay', () => {
        expect(cardsDealtBy(hand, new Date('2026-12-27T09:50:00Z'))).toEqual([]);
    });

    it('builds the hand up as the cards are dealt, in the order they were dealt', () => {
        expect(cardsDealtBy(hand, new Date('2026-12-27T10:00:00Z')).map(c => c.card)).toEqual(['kh']);
        expect(cardsDealtBy(hand, new Date('2026-12-27T10:15:00Z')).map(c => c.card)).toEqual(['kh', 'qd']);
        expect(cardsDealtBy(hand, new Date('2026-12-27T11:00:00Z')).map(c => c.card)).toEqual(['kh', 'qd', 'as']);
    });

    it('shows the whole hand live (no replay time)', () => {
        expect(cardsDealtBy(hand, null)).toBe(hand);
        expect(cardsDealtBy(undefined, null)).toEqual([]);
    });

    it('always shows a card without a time of its own', () => {
        const old = [{ card: 'as', time: null }, { card: 'kh' }];
        expect(cardsDealtBy(old, new Date('2000-01-01T00:00:00Z'))).toHaveLength(2);
    });
});
