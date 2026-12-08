import { getCookie } from '../../utils/csrf';
import { reverse } from '../../urls';
import {
    AdminTeamRegistrationPayload,
    ContestTeamListItem,
    ImportTeamsResult,
    RegisteredContestTeam,
    NavigationTaskCreatePayload,
    NavigationTaskCreateResponse,
    ScorecardChoice,
    TaskTemplatesResponse,
} from './types';
import { ContestCreationFormValues } from './schemas/contestCreationSchema';
import { Contest } from '../mission-dashboard/types';
import { ScoringExplanation } from '../../utils/taskScore';

type ErrorMessage = string | string[];

async function getErrorMessages(response: Response): Promise<ErrorMessage> {
    try {
        const errorData = await response.json();
        if (Array.isArray(errorData) && errorData.every(item => typeof item === 'string')) {
            return errorData;
        } else if (typeof errorData === 'object' && errorData !== null && 'detail' in errorData) {
            return errorData.detail;
        }
        return JSON.stringify(errorData);
    } catch {
        return response.statusText;
    }
}

const getAuthHeaders = () => ({
    'Content-Type': 'application/json',
    'X-CSRFToken': getCookie('csrftoken')!,
});

export const fetchTaskTemplates = async (editableRouteId?: number): Promise<TaskTemplatesResponse> => {
    let url = reverse('editableroutes-task-templates');
    if (editableRouteId) {
        url += `?editable_route=${editableRouteId}`;
    }
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`Failed to fetch task templates: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

export const fetchScorecardChoices = async (taskType?: string, taskSubtype?: string): Promise<ScorecardChoice[]> => {
    let url = reverse('scorecards-choices');
    if (taskType) {
        url += `?task_type=${encodeURIComponent(taskType)}`;
        if (taskSubtype) {
            url += `&task_subtype=${encodeURIComponent(taskSubtype)}`;
        }
    }
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`Failed to fetch scorecards: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

/**
 * How a task of this type is scored with this scorecard, in plain language, before the task exists (the creation flow).
 * `overrides` previews a choice that is not saved yet (qmax_policy).
 */
export const fetchTaskTypeExplanation = async (
    taskSubtype: string,
    scorecard?: string,
    overrides: { qmax_policy?: string } = {}
): Promise<ScoringExplanation> => {
    const params = new URLSearchParams({ task_subtype: taskSubtype });
    if (scorecard) params.set('scorecard', scorecard);
    if (overrides.qmax_policy) params.set('qmax_policy', overrides.qmax_policy);
    const response = await fetch(`${reverse('scorecards-explanation')}?${params.toString()}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch the scoring explanation: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

export const createContest = async (payload: ContestCreationFormValues): Promise<Contest> => {
    const url = reverse('contests-list');
    const response = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
    });
    if (!response.ok) {
        throw new Error(`Failed to create contest: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

export const fetchContestTeams = async (contestId: number): Promise<ContestTeamListItem[]> => {
    const url = reverse('contests-teams', contestId);
    const response = await fetch(url, { headers: { 'Content-Type': 'application/json' } });
    if (!response.ok) {
        throw new Error(`Failed to fetch registered teams: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

// Pulls a File out of a nested payload object (if one was attached) and removes it from that
// object - it can't travel inside the JSON-stringified "payload" field alongside the rest of the
// form data, so it goes into its own multipart field instead. See ContestViewSet.register_team
// for the matching server-side reassembly.
export function extractPictureFile<K extends string>(entity: Record<string, unknown> | undefined, key: K): File | undefined {
    const value = entity?.[key];
    if (value instanceof File) {
        delete entity![key];
        return value;
    }
    return undefined;
}

export const registerTeam = async (
    contestId: number,
    payload: AdminTeamRegistrationPayload
): Promise<RegisteredContestTeam> => {
    const url = reverse('contests-register-team', contestId);
    const pilotPicture = extractPictureFile(payload.pilot, 'picture');
    const copilotPicture = extractPictureFile(payload.copilot, 'picture');
    const aeroplanePicture = extractPictureFile(payload.aeroplane, 'picture');
    const clubLogo = extractPictureFile(payload.club, 'logo');

    let response: Response;
    if (pilotPicture || copilotPicture || aeroplanePicture || clubLogo) {
        const formData = new FormData();
        formData.append('payload', JSON.stringify(payload));
        if (pilotPicture) formData.append('pilot_picture', pilotPicture);
        if (copilotPicture) formData.append('copilot_picture', copilotPicture);
        if (aeroplanePicture) formData.append('aeroplane_picture', aeroplanePicture);
        if (clubLogo) formData.append('club_logo', clubLogo);
        response = await fetch(url, {
            method: 'POST',
            // No Content-Type here - the browser sets multipart/form-data with the right boundary.
            headers: { 'X-CSRFToken': getCookie('csrftoken')! },
            body: formData,
        });
    } else {
        response = await fetch(url, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify(payload),
        });
    }
    if (!response.ok) {
        throw new Error(`Failed to register team: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

export const removeTeamFromContest = async (contestId: number, contestTeamId: number): Promise<void> => {
    const url = reverse('contestteams-detail', contestId, contestTeamId);
    const response = await fetch(url, {
        method: 'DELETE',
        headers: getAuthHeaders(),
    });
    if (!response.ok) {
        throw new Error(`Failed to remove team: ${await getErrorMessages(response)}`);
    }
};

const PICTURE_BACKGROUND_POLL_INTERVAL_MS = 2000;
// The server works on one picture in some seconds; a minute or two without an answer means the worker is not there.
const PICTURE_BACKGROUND_MAX_POLLS = 90;

type PictureBackgroundStatus =
    | { status: 'pending' }
    | { status: 'complete'; picture: string }
    | { status: 'error'; message: string };

/** The job did not finish while we waited; it may still be running, so the caller can wait for it again. */
export class PictureBackgroundTimeoutError extends Error {
    constructor() {
        super('The background could not be removed yet: the server has not answered in time. You can check again.');
        this.name = 'PictureBackgroundTimeoutError';
    }
}

/**
 * Asks for the status of the job that removes a background until it is complete (resolves with the url of the new
 * picture) or has failed (throws, with a message the user can read). `sleep` is a parameter so tests do not wait.
 */
export async function waitForPictureBackground(
    statusCheckUrl: string,
    sleep: (milliseconds: number) => Promise<void> = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds))
): Promise<string> {
    for (let attempt = 0; attempt < PICTURE_BACKGROUND_MAX_POLLS; attempt++) {
        let status: PictureBackgroundStatus | null = null;
        try {
            const response = await fetch(statusCheckUrl, { headers: { Accept: 'application/json' } });
            if (response.ok) status = await response.json();
        } catch {
            // A failed request is tried again
        }
        if (status?.status === 'complete') return status.picture;
        if (status?.status === 'error') throw new Error(status.message);
        await sleep(PICTURE_BACKGROUND_POLL_INTERVAL_MS);
    }
    throw new PictureBackgroundTimeoutError();
}

/**
 * Removes the background of the person's picture and resolves with the url of the new picture. Without
 * `resumeStatusUrl` it starts a job (and tells its status url to `onStarted`); with one it only waits for that job
 * again, so that checking again after a timeout does not start a second job.
 */
export const removePersonPictureBackground = async (
    contestId: number,
    personId: number,
    options: {
        resumeStatusUrl?: string | null;
        onStarted?: (statusUrl: string) => void;
        sleep?: (milliseconds: number) => Promise<void>;
    } = {}
): Promise<string> => {
    let statusUrl = options.resumeStatusUrl ?? null;
    if (!statusUrl) {
        const url = reverse('contests-remove-person-picture-background', contestId, personId);
        const response = await fetch(url, {
            method: 'POST',
            headers: getAuthHeaders(),
        });
        if (!response.ok) {
            throw new Error(`The background could not be removed: ${await getErrorMessages(response)}`);
        }
        statusUrl = (await response.json()).status_check_url as string;
        options.onStarted?.(statusUrl);
    }
    return waitForPictureBackground(statusUrl, options.sleep);
};

export const importTeams = async (
    contestId: number,
    sourceContestId: number,
    teamIds?: number[]
): Promise<ImportTeamsResult> => {
    const url = reverse('contests-import-teams', contestId);
    const response = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ source_contest: sourceContestId, ...(teamIds ? { team_ids: teamIds } : {}) }),
    });
    if (!response.ok) {
        throw new Error(`Failed to import teams: ${await getErrorMessages(response)}`);
    }
    return response.json();
};

export const createNavigationTask = async (
    contestId: number,
    payload: NavigationTaskCreatePayload
): Promise<NavigationTaskCreateResponse> => {
    const url = reverse('navigationtasks-list', contestId);
    const response = await fetch(url, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
    });
    if (!response.ok) {
        const error = new Error(`Failed to create navigation task: ${await getErrorMessages(response)}`) as Error & {
            status?: number;
        };
        error.status = response.status;
        throw error;
    }
    return response.json();
};
