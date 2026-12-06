import { describe, expect, it } from 'vitest';
import { explainOverlaps } from './overlapExplanations';

describe('explainOverlaps', () => {
    it('only talks about trackers for a tracker conflict', () => {
        const [text, ...rest] = explainOverlaps([{ reason: 'Tracker collision' }]);

        expect(text).toContain('tracker is shared');
        expect(rest).toEqual([]);
    });

    it('talks about the aircraft for an aircraft conflict and not about the tracker', () => {
        const texts = explainOverlaps([{ reason: 'Aircraft collision' }]);

        expect(texts).toHaveLength(1);
        expect(texts[0]).toContain('aircraft');
        expect(texts[0]).not.toContain('tracker is shared');
    });

    it('gives each kind once, across tasks', () => {
        const texts = explainOverlaps([{ reason: 'Aircraft collision, Pilot collision' }, { reason: 'Pilot collision' }]);

        expect(texts).toHaveLength(2);
    });
});
