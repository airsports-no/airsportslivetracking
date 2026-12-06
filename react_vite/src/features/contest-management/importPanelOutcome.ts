import type { ImportTeamsResult } from './types';

/** What the import panel shows about the last import: one result or one error, never a stale one beside a new one. */
export interface ImportOutcome {
    result: ImportTeamsResult | null;
    error: string | null;
}

export type ImportOutcomeEvent =
    | { type: 'sourceChanged' }
    | { type: 'started' }
    | { type: 'succeeded'; result: ImportTeamsResult }
    | { type: 'failed'; error: string };

export const noOutcome: ImportOutcome = { result: null, error: null };

export const importOutcomeReducer = (state: ImportOutcome, event: ImportOutcomeEvent): ImportOutcome => {
    switch (event.type) {
        case 'sourceChanged':
        case 'started':
            return noOutcome;
        case 'succeeded':
            return { result: event.result, error: null };
        case 'failed':
            return { result: null, error: event.error };
        default:
            return state;
    }
};
