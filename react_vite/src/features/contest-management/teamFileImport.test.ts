import { describe, expect, it } from 'vitest';
import { TeamFileResult, TeamFileRow, canConfirmImport, checkSummaryText, importSummaryText, planText } from './teamFileImport';

const summary = (overrides: Partial<TeamFileResult['summary']> = {}) => ({
    total: 0,
    ready: 0,
    imported: 0,
    already_registered: 0,
    error: 0,
    ...overrides,
});
const result = (overrides: Partial<TeamFileResult['summary']>): TeamFileResult => ({
    summary: summary(overrides),
    file_notices: [],
    rows: [],
});
const row = (overrides: Partial<TeamFileRow>): TeamFileRow => ({
    row: 2,
    pilot_name: 'Pia Exampleson',
    copilot_name: '',
    status: 'ready',
    errors: [],
    notices: [],
    plan: {},
    ...overrides,
});

describe('checkSummaryText', () => {
    it('says how many teams are ready and how many rows need fixing', () => {
        expect(checkSummaryText(summary({ ready: 14, error: 2 }))).toBe('14 teams ready, 2 rows need fixing');
    });

    it('uses the singular and leaves out empty parts', () => {
        expect(checkSummaryText(summary({ ready: 1, error: 1 }))).toBe('1 team ready, 1 row needs fixing');
        expect(checkSummaryText(summary({ ready: 3 }))).toBe('3 teams ready');
    });

    it('mentions rows that are already registered', () => {
        expect(checkSummaryText(summary({ ready: 0, already_registered: 4 }))).toBe('0 teams ready, 4 already registered');
    });
});

describe('importSummaryText', () => {
    it('says how many were imported and skipped', () => {
        expect(importSummaryText(summary({ imported: 12, error: 2, already_registered: 1 }))).toBe(
            '12 teams imported, 2 rows skipped, 1 already registered'
        );
        expect(importSummaryText(summary({ imported: 1 }))).toBe('1 team imported');
    });
});

describe('canConfirmImport', () => {
    it('is false before a check and when no row is ready', () => {
        expect(canConfirmImport(null)).toBe(false);
        expect(canConfirmImport(result({ ready: 0, error: 3 }))).toBe(false);
        expect(canConfirmImport(result({ ready: 0, already_registered: 3 }))).toBe(false);
    });

    it('is true when at least one row is ready', () => {
        expect(canConfirmImport(result({ ready: 1, error: 3 }))).toBe(true);
    });
});

describe('planText', () => {
    it('describes what will be found and created', () => {
        const text = planText(
            row({ plan: { team: 'new', pilot: 'existing', copilot: null, aircraft: 'new', club: 'existing' } })
        );
        expect(text).toBe('Pilot found · Aircraft will be created · Club found');
    });

    it('is empty for a row with errors and explicit for an already registered one', () => {
        expect(planText(row({ status: 'error', errors: ['x'] }))).toBe('');
        expect(planText(row({ status: 'already_registered' }))).toBe('Already registered');
    });
});
