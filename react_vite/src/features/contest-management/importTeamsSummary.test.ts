import { describe, expect, it } from 'vitest';
import { importTeamsSummary } from './importTeamsSummary';

const result = (imported: number, already: string[] = [], notImported: { team: string; reason: string }[] = []) => ({
    imported: Array.from({ length: imported }, () => ({}) as never),
    already_registered: already,
    not_imported: notImported,
});

describe('importTeamsSummary', () => {
    it('says how many were imported when nothing was skipped', () => {
        expect(importTeamsSummary(result(3))).toBe('3 teams imported.');
        expect(importTeamsSummary(result(1))).toBe('1 team imported.');
    });

    it('says how many were already registered', () => {
        expect(importTeamsSummary(result(8, ['A', 'B']))).toBe('8 teams imported, 2 were already registered.');
        expect(importTeamsSummary(result(0, ['A']))).toBe('0 teams imported, 1 was already registered.');
    });

    it('counts the teams that could not be imported', () => {
        expect(importTeamsSummary(result(1, [], [{ team: 'X', reason: 'r' }]))).toBe(
            '1 team imported, 1 could not be imported.'
        );
    });
});
