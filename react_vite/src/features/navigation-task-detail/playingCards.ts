/** The index of the first waypoint that has not been dealt a card, or -1 when every one has. */
export function firstGateWithoutCard(waypointNames: string[], cards: { waypoint_name: string | null }[]): number {
  const dealt = new Set(cards.map((c) => c.waypoint_name));
  return waypointNames.findIndex((name) => !dealt.has(name));
}

/**
 * The value of the hand as the score counts it: points out of 1000, which a royal flush is worth (the API's
 * "relative score"), not a percentage.
 */
export function handValueText(hand: string, relativeScore: string): string {
  const points = Number(relativeScore);
  return `Current hand: ${hand}, worth ${Number.isFinite(points) ? points.toFixed(0) : relativeScore} points (a royal flush is worth 1000)`;
}
