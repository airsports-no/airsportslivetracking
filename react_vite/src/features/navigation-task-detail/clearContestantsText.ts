import { ClearContestantsResult } from './api';

/** The question of "Clear contestants": only flights that have not flown are deleted (the rule of the batch update). */
export const CLEAR_CONTESTANTS_CONFIRMATION =
  'Remove the contestants that have not flown from this navigation task?\n\n' +
  'Flights that have started, have a track or a score, or whose calculator is running or about to start are kept, ' +
  'with their tracks and scores, and listed afterwards. The teams stay registered for the contest.';

/** The question of the separate, explicit choice that deletes flown flights too. */
export const DELETE_ALL_CONTESTANTS_CONFIRMATION =
  'Delete EVERY contestant of this navigation task, including flights that have flown?\n\n' +
  'Their tracks, scores and the team results of this task are deleted permanently. This cannot be undone. ' +
  'To keep the flown flights, use "Clear contestants" instead.';

/** One line saying what the clear did. */
export const clearContestantsSummary = (result: ClearContestantsResult): string => {
  const removed = `Removed ${result.deleted} contestant(s).`;
  if (result.kept.length === 0) return removed;
  return `${removed} Kept ${result.kept.length} flight(s) that have flown or are being scored.`;
};
