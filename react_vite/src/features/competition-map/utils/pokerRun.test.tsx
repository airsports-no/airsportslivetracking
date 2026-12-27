import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { gateTimesForLabels, isCardEntry, isPokerRun } from './pokerRun';
import GatesTable from '../components/hud/GatesTable';
import { waypointLabelText } from '../components/track-renderers/waypointLabel';
import { GateResult, ScoreLogEntry } from '../types';

const entry = (id: number, message: string, points: number): ScoreLogEntry => ({
    id, time: '2026-12-27T10:00:00Z', gate: 'WP1', message, string: message, points, type: 'anomaly', contestant: 1,
});
const entries = [
    entry(1, 'Received card 9 of clubs, current hand is High Card', 3),
    entry(2, 'Received card Ace of clubs, current hand is Pair', 124),
    entry(3, 'Removed card 9 of clubs, current hand is High Card', -3),
    entry(4, 'Entered penalty zone Town', -50),
];
const gate: GateResult = {
    gate: 'WP1', type: 'tp', planned: '2026-12-27T10:00:00Z', actual: '2026-12-27T10:01:00Z', offset_seconds: 60,
    points: 0, missed: false, time_check: true,
} as GateResult;
const table = (pokerRun: boolean) => renderToStaticMarkup(
    <GatesTable gateResults={[gate]} entries={entries} pointsArePenalties={false} onSelect={() => {}} pokerRun={pokerRun} />,
);

describe('poker run', () => {
    it('is recognised from a task type list or a single string', () => {
        expect(isPokerRun(['poker'])).toBe(true);
        expect(isPokerRun('poker')).toBe(true);
        expect(isPokerRun(['precision'])).toBe(false);
        expect(isPokerRun(undefined)).toBe(false);
    });

    it('tells the card entries from the penalties', () => {
        expect(entries.map(isCardEntry)).toEqual([true, true, true, false]);
    });

    it('shows the value of the hand as the hand, and no gate times', () => {
        const html = table(true);
        expect(html).toContain('>Hand<');
        expect(html).toContain('>+124<');
        expect(html).toContain('>Penalties<');
        expect(html).toContain('>-50<');
        expect(html).not.toContain('Other penalties');
        expect(html).not.toContain('Gate timing');
        expect(html).not.toContain('Required');
    });

    it('keeps the gate list for a timed task', () => {
        const html = table(false);
        expect(html).toContain('Required');
        expect(html).toContain('Other penalties');
    });

    it('labels the gates on the map without times', () => {
        const times = { WP1: '2026-12-27T10:00:00Z' };
        const wp1 = { name: 'WP1', type: 'tp' };
        expect(waypointLabelText(wp1, gateTimesForLabels(['poker'], times))).toBe('WP1');
        expect(waypointLabelText(wp1, gateTimesForLabels(['precision'], times))).toMatch(/^WP1 \d\d:\d\d:\d\d$/);
    });
});
