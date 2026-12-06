import { describe, expect, it } from 'vitest';
import { importOutcomeReducer, noOutcome } from './importPanelOutcome';

const result = { imported: [], already_registered: [], not_imported: [] };

describe('importOutcomeReducer', () => {
    it('clears an earlier success when a new import starts, so a later failure is not shown beside it', () => {
        const chosen = importOutcomeReducer(noOutcome, { type: 'sourceChanged', source: 1 });
        const succeeded = importOutcomeReducer(chosen, { type: 'succeeded', source: 1, result });
        const started = importOutcomeReducer(succeeded, { type: 'started' });
        expect(started).toEqual({ source: 1, result: null, error: null });
        expect(importOutcomeReducer(started, { type: 'failed', error: 'boom', source: 1 })).toEqual({
            source: 1,
            result: null,
            error: 'boom',
        });
    });

    it('clears the outcome when the source contest changes', () => {
        expect(importOutcomeReducer({ source: 1, result, error: null }, { type: 'sourceChanged', source: 2 })).toEqual({
            source: 2,
            result: null,
            error: null,
        });
        expect(importOutcomeReducer({ source: 1, result: null, error: 'x' }, { type: 'sourceChanged', source: null })).toEqual(
            noOutcome
        );
    });

    it('ignores the completion of an import whose source is no longer the chosen one', () => {
        const switched = importOutcomeReducer({ source: 1, result: null, error: null }, { type: 'sourceChanged', source: 2 });
        expect(importOutcomeReducer(switched, { type: 'succeeded', source: 1, result })).toBe(switched);
        expect(importOutcomeReducer(switched, { type: 'failed', error: 'late', source: 1 })).toBe(switched);
    });
});
