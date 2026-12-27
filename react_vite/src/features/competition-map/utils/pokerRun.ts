import type { ScoreLogEntry } from '../types';

/** Whether the scorecard's task type (a list, or a single string for older scorecards) is a poker run. */
export function isPokerRun(taskType: string[] | string | null | undefined): boolean {
    const types = Array.isArray(taskType) ? taskType : taskType ? [taskType] : [];
    return types.some(t => t.includes('poker'));
}

/** A log entry for a card dealt or taken away: its points are the change in the value of the hand. */
export function isCardEntry(entry: Pick<ScoreLogEntry, 'message'>): boolean {
    return entry.message.startsWith('Received card') || entry.message.startsWith('Removed card');
}

/** The gate times a map label may show: none for a poker run, whose gates have no times and are flown in any order. */
export function gateTimesForLabels(
    taskType: string[] | string | null | undefined,
    gateTimes: Record<string, string> | null | undefined,
): Record<string, string> | null {
    return isPokerRun(taskType) ? null : gateTimes ?? null;
}
