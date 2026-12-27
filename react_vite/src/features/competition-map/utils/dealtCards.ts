import type { PlayingCardData } from '../types';

/**
 * The hand as it was at `at` (a replay's time): only the cards dealt by then, in the order they were dealt. Without a
 * time (live) the whole hand. A card without a time of its own (dealt before the time was recorded) is always shown,
 * as there is no telling when it was dealt.
 */
export function cardsDealtBy(cards: PlayingCardData[] | undefined, at?: Date | null): PlayingCardData[] {
    if (!cards) return [];
    if (!at) return cards;
    const limit = at.getTime();
    return cards
        .filter(card => !card.time || new Date(card.time).getTime() <= limit)
        .sort((a, b) => (a.time ? new Date(a.time).getTime() : 0) - (b.time ? new Date(b.time).getTime() : 0));
}
