import type { ImportTeamsResult } from './types';

/** What the import panel shows about the last import: one result or one error, never a stale one beside a new one. */
export interface ImportOutcome {
    /** The source contest currently chosen; a completion for another source is ignored. */
    source: number | null;
    result: ImportTeamsResult | null;
    error: string | null;
}

export type ImportOutcomeEvent =
    | { type: 'sourceChanged'; source: number | null }
    | { type: 'started' }
    | { type: 'succeeded'; source: number; result: ImportTeamsResult }
    | { type: 'failed'; error: string; source?: number };

export const noOutcome: ImportOutcome = { source: null, result: null, error: null };

export const importOutcomeReducer = (state: ImportOutcome, event: ImportOutcomeEvent): ImportOutcome => {
    switch (event.type) {
        case 'sourceChanged':
            return { source: event.source, result: null, error: null };
        case 'started':
            return { source: state.source, result: null, error: null };
        case 'succeeded':
            if (event.source !== state.source) return state;
            return { source: state.source, result: event.result, error: null };
        case 'failed':
            if (event.source !== undefined && event.source !== state.source) return state;
            return { source: state.source, result: null, error: event.error };
        default:
            return state;
    }
};
