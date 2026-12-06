import type { ImportTeamsResult } from './types';

const teams = (count: number) => `${count} ${count === 1 ? 'team' : 'teams'}`;

/** One sentence about what an import did, e.g. "8 teams imported, 2 were already registered." */
export const importTeamsSummary = (result: ImportTeamsResult): string => {
    const parts = [`${teams(result.imported.length)} imported`];
    if (result.already_registered.length > 0) {
        const n = result.already_registered.length;
        parts.push(`${n} ${n === 1 ? 'was' : 'were'} already registered`);
    }
    if (result.not_imported.length > 0) {
        parts.push(`${result.not_imported.length} could not be imported`);
    }
    return `${parts.join(', ')}.`;
};
