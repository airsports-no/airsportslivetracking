import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import GatesTable from './GatesTable';
import { GateResult } from '../../types';

const result = (gate: string, overrides: Partial<GateResult> = {}): GateResult => ({
    gate,
    type: 'tp',
    time_check: true,
    hidden: false,
    planned: '2026-12-27T06:30:00Z',
    actual: '2026-12-27T06:30:01Z',
    offset_seconds: 1,
    missed: false,
    points: 0,
    ...overrides,
});

const table = (gateResults: GateResult[]) => renderToStaticMarkup(
    <GatesTable gateResults={gateResults} entries={[]} timeZone="UTC" pointsArePenalties={false}
        scoring={{ scoring_model: 'quality', task_value: 1000 }} onSelect={() => {}} />,
);

describe('GatesTable', () => {
    it('totals timed gates as gate timing and shows their required time', () => {
        const html = table([result('WP 2')]);
        expect(html).toContain('Gate timing (raw points)');
        expect(html).toContain('06:30:00');
    });
    it('gives a gate whose time does not score no required time, and totals its points as gates (2.A1)', () => {
        const html = table([
            result('WP 2'),
            result('Secret 5', {
                type: 'secret', hidden: true, time_check: false, planned: '2026-12-27T06:31:24Z', actual: null,
                offset_seconds: null, missed: true, points: -250,
            }),
        ]);
        expect(html).toContain('Gates (raw points)');
        expect(html).not.toContain('Gate timing');
        expect(html).not.toContain('06:31:24');
        expect(html).toContain('Missed');
    });
});
