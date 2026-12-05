import { describe, expect, it } from 'vitest';
import { canSubmitTaskDetails, resolveScorecardSelection } from './navigationTaskFlow';

describe('scorecard selection', () => {
    const options = [{ value: 'fai_precision_2020' }, { value: 'other' }];

    it('keeps a scorecard that is still on offer', () => {
        expect(resolveScorecardSelection(options, 'other')).toBe('other');
    });

    it('holds the first choice, the one the select shows, when nothing valid is chosen', () => {
        expect(resolveScorecardSelection(options, '')).toBe('fai_precision_2020');
        expect(resolveScorecardSelection(options, 'stale')).toBe('fai_precision_2020');
    });

    it('holds nothing when there are no choices', () => {
        expect(resolveScorecardSelection([], 'stale')).toBe('');
    });

    it('cannot be submitted while the scorecards load or the form is submitting', () => {
        expect(canSubmitTaskDetails(false, true)).toBe(false);
        expect(canSubmitTaskDetails(true, false)).toBe(false);
        expect(canSubmitTaskDetails(false, false)).toBe(true);
    });
});
