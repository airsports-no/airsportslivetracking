import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import GatesTable from './GatesTable';
import { GateResult, ScoreLogEntry } from '../../types';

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

const table = (gateResults: GateResult[], entries: ScoreLogEntry[] = []) => renderToStaticMarkup(
    <GatesTable gateResults={gateResults} entries={entries} timeZone="UTC" pointsArePenalties={false}
        scoring={{ scoring_model: 'quality', task_value: 1000 }} onSelect={() => {}} />,
);

const logEntry = (id: number, gate: string, points: number, overrides: Partial<ScoreLogEntry> = {}): ScoreLogEntry => ({
    id, time: '2026-12-27T06:27:14Z', gate, message: '', string: '', points, type: 'information', contestant: 1,
    score_kind: 'achievement', planned: '2026-12-27T06:27:14Z', actual: '2026-12-27T06:27:14Z', ...overrides,
});

describe('GatesTable', () => {
    it('keeps measures (2.A4 S, 2.A3 V) out of the other penalties and shows them as measures', () => {
        const scoring = {
            scoring_model: 'quality', task_value: 1000,
            score_measures: {
                speed_term: { symbol: 'S', unit: 'kt', is_change: false },
                contract_points: { symbol: 'V', unit: '', is_change: true },
            },
        };
        const entries = [
            logEntry(1, 'FP', 62.4, { score_type: 'speed_term' }),
            logEntry(2, 'WP 2', 1, { score_type: 'contract_points' }),
            logEntry(3, 'WP 3', 1, { score_type: 'contract_points' }),
            logEntry(4, 'WP 3', -12, { score_type: 'backtracking', score_kind: 'penalty' }),
        ];
        const html = renderToStaticMarkup(
            <GatesTable gateResults={[result('WP 2')]} entries={entries} timeZone="UTC" pointsArePenalties={false}
                scoring={scoring} onSelect={() => {}} />,
        );
        // Only the backtracking penalty is raw points of the other penalties, not 62.4 + 2 - 12
        expect(html).toMatch(/>\u221212<\/div><div class="hud-label">Other penalties/);
        expect(html).toContain('S = 62.4 kt');
        expect(html).toContain('V +2');
    });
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
    it('shows the turnpoint hunt sequence bonus as its own row and total, not as the last gate (2.A6)', () => {
        // The bonus is logged on CP3 at the end of the flight; CP3 itself was crossed on time.
        const cp3 = result('CP3', { planned: '2026-12-27T06:27:14Z', actual: '2026-12-27T06:27:14Z', offset_seconds: 0, points: 200 });
        const entries = [
            logEntry(1, 'CP3', 200, { score_type: 'turnpoint_hunt_time_gate_value', message: 'time gate crossed 0 s late' }),
            logEntry(2, 'CP3', 250, {
                score_type: 'turnpoint_hunt_sequence_bonus', message: 'full declared sequence achieved',
                time: '2026-12-27T06:28:14Z', actual: '2026-12-27T06:28:14Z',
            }),
        ];
        const html = table([cp3], entries);
        expect(html).toContain('Sequence bonus (raw points)');
        expect(html).toContain('+250');
        // The gate timing total is the gate's own 200, and nothing of the bonus is counted as other penalties.
        expect(html).toContain('>+200<');
        expect(html).not.toContain('+450');
        expect(html).not.toContain('+60 s');
        expect(html).toMatch(/Other penalties \(raw points\)/);
        expect(html).not.toMatch(/>\+250<\/div><div class="hud-label">Other/);
    });
    it('has no bonus row without a bonus', () => {
        expect(table([result('CP3')])).not.toContain('Sequence bonus');
    });
});
