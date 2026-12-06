import { describe, expect, it } from 'vitest';
import { importOutcomeReducer, noOutcome } from './importPanelOutcome';

const result = { imported: [], already_registered: [], not_imported: [] };

describe('importOutcomeReducer', () => {
    it('clears an earlier success when a new import starts, so a later failure is not shown beside it', () => {
        const succeeded = importOutcomeReducer(noOutcome, { type: 'succeeded', result });
        const started = importOutcomeReducer(succeeded, { type: 'started' });
        expect(started).toEqual(noOutcome);
        expect(importOutcomeReducer(started, { type: 'failed', error: 'boom' })).toEqual({ result: null, error: 'boom' });
    });

    it('clears the outcome when the source contest changes', () => {
        expect(importOutcomeReducer({ result, error: null }, { type: 'sourceChanged' })).toEqual(noOutcome);
        expect(importOutcomeReducer({ result: null, error: 'x' }, { type: 'sourceChanged' })).toEqual(noOutcome);
    });
});
