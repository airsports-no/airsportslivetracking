import { getCookie } from '../../utils/csrf';
import { reverse } from '../../urls';

export type TeamFileRowStatus = 'ready' | 'already_registered' | 'imported' | 'error';

export interface TeamFileRow {
    row: number;
    pilot_name: string;
    copilot_name: string;
    status: TeamFileRowStatus;
    errors: string[];
    notices: string[];
    notice?: string;
    plan: {
        team?: 'new' | 'existing';
        pilot?: 'new' | 'existing';
        copilot?: 'new' | 'existing' | null;
        aircraft?: 'new' | 'existing';
        club?: 'new' | 'existing';
    };
}

export interface TeamFileSummary {
    total: number;
    ready: number;
    imported: number;
    already_registered: number;
    error: number;
}

export interface TeamFileResult {
    summary: TeamFileSummary;
    file_notices: string[];
    rows: TeamFileRow[];
    // SHA-256 of the checked file; the import must send it back so a different file cannot be imported.
    fingerprint?: string;
}

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

// "14 teams ready, 2 rows need fixing" - the headline of the check table.
export function checkSummaryText(summary: TeamFileSummary): string {
    const parts = [`${plural(summary.ready, 'team', 'teams')} ready`];
    if (summary.error > 0) parts.push(`${plural(summary.error, 'row needs', 'rows need')} fixing`);
    if (summary.already_registered > 0) parts.push(`${summary.already_registered} already registered`);
    return parts.join(', ');
}

// "12 teams imported, 2 rows skipped" - the headline of the result.
export function importSummaryText(summary: TeamFileSummary): string {
    const parts = [`${plural(summary.imported, 'team', 'teams')} imported`];
    if (summary.error > 0) parts.push(`${plural(summary.error, 'row', 'rows')} skipped`);
    if (summary.already_registered > 0) parts.push(`${summary.already_registered} already registered`);
    return parts.join(', ');
}

// The confirm button is only enabled when at least one row would become a team.
export function canConfirmImport(check: TeamFileResult | null): boolean {
    return !!check && check.summary.ready > 0;
}

const word = (value: 'new' | 'existing' | null | undefined, noun: string) =>
    value === 'existing' ? `${noun} found` : value === 'new' ? `${noun} will be created` : '';

// What will happen to a ready row, in plain words.
export function planText(row: TeamFileRow): string {
    if (row.status === 'already_registered') return 'Already registered';
    if (row.status === 'error') return '';
    const { plan } = row;
    return [word(plan.pilot, 'Pilot'), word(plan.copilot, 'Co-pilot'), word(plan.aircraft, 'Aircraft'), word(plan.club, 'Club')]
        .filter(Boolean)
        .join(' · ');
}

async function errorMessage(response: Response): Promise<string> {
    try {
        const data = await response.json();
        if (typeof data === 'string') return data;
        if (data && typeof data === 'object') {
            const values = Object.values(data).flat().map(String);
            if (values.length) return values.join(' ');
        }
    } catch {
        // fall through
    }
    return response.statusText || 'The request failed';
}

async function postFile(name: string, contestId: number, file: File, fingerprint?: string): Promise<TeamFileResult> {
    const formData = new FormData();
    formData.append('file', file);
    if (fingerprint !== undefined) formData.append('fingerprint', fingerprint);
    const response = await fetch(reverse(name, contestId), {
        method: 'POST',
        // No Content-Type: the browser sets multipart/form-data with the boundary.
        headers: { 'X-CSRFToken': getCookie('csrftoken')! },
        body: formData,
    });
    if (!response.ok) throw new Error(await errorMessage(response));
    return response.json();
}

export const checkTeamsFile = (contestId: number, file: File) => postFile('contests-check-teams-file', contestId, file);
export const importTeamsFile = (contestId: number, file: File, fingerprint: string) =>
    postFile('contests-import-teams-file', contestId, file, fingerprint);
export const teamsFileTemplateUrl = (contestId: number) => reverse('contests-teams-file-template', contestId);
