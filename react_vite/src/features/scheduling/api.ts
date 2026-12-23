import { reverse } from "../../urls";
import { getCookie } from "../../utils/csrf";

type ErrorMessage = string | string[];

type ApiErrorPayload = {
    detail?: ErrorMessage;
    error?: ErrorMessage;
    messages?: ErrorMessage;
    [key: string]: unknown;
};

const flattenErrorMessage = (value: unknown, fallbackLabel?: string): string | null => {
    if (Array.isArray(value)) {
        const parts = value.map((item) => flattenErrorMessage(item)).filter(Boolean);
        if (parts.length === 0) return null;
        return fallbackLabel ? `${fallbackLabel}: ${parts.join(', ')}` : parts.join(', ');
    }
    if (typeof value === "string") {
        return fallbackLabel ? `${fallbackLabel}: ${value}` : value;
    }
    return null;
};

const getPrimaryApiErrorMessage = (errorData: ApiErrorPayload, fallback: string): string => {
    const explicitMessage = flattenErrorMessage(errorData.detail) || flattenErrorMessage(errorData.error);
    if (explicitMessage) return explicitMessage;

    for (const [key, value] of Object.entries(errorData)) {
        const message = flattenErrorMessage(value, key);
        if (message) return message;
    }

    return fallback;
};

export const fetchScheduleCapacityPreview = async (
    contestId: number,
    navigationTaskId: number,
    contestTeamIds: number[],
    firstTakeoffTime?: string,
) => {
    const url = new URL(reverse("navigationtasks-schedule-capacity-preview", contestId, navigationTaskId), window.location.origin);
    if (contestTeamIds.length > 0) {
        url.searchParams.set("contest_teams", contestTeamIds.join(","));
    }
    if (firstTakeoffTime) {
        url.searchParams.set("first_takeoff_time", firstTakeoffTime);
    }
    const response = await fetch(url.toString(), {
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
        },
    });
    if (!response.ok) {
        const errorData = await response.json() as ApiErrorPayload;
        throw new Error(getPrimaryApiErrorMessage(errorData, "Failed to fetch schedule capacity preview"));
    }
    return response.json();
};

/** The fields of the scheduling form the server can refuse, by the name the API uses. */
export const SCHEDULE_FIELDS = [
    "first_takeoff_time",
    "next_takeoff_time",
    "minutes_between_contestants_at_start",
    "minutes_between_contestants_at_finish",
    "minutes_for_aircraft_switch",
    "minutes_for_tracker_switch",
    "minutes_for_crew_switch",
    "tracker_lead_time_minutes",
] as const;

export class ScheduleApiError extends Error {
    /** The server's reasons in full, one per line (a refusal can name several clashing flights). */
    messages: string[];
    /** Messages keyed by form field, for showing next to the field. */
    fieldErrors: Record<string, string>;
    /** The server's machine-readable reason, e.g. "plan_changed" (the run would not do what was shown). */
    code?: string;
    /** With "plan_changed": what the run would do now, to be looked at and confirmed instead. */
    plan?: any;
    /** With "plan_changed": the warnings of that plan (not of the one that was shown). */
    warnings?: string[];

    constructor(
        messages: string[],
        fieldErrors: Record<string, string> = {},
        code?: string,
        plan?: any,
        warnings?: string[],
    ) {
        super(messages.join(" "));
        this.name = "ScheduleApiError";
        this.messages = messages;
        this.fieldErrors = fieldErrors;
        this.code = code;
        this.plan = plan;
        this.warnings = warnings;
    }
}

const GENERIC_SCHEDULE_ERROR = "Failed to schedule contestants";

/**
 * Turns the body of a failed scheduling request into what the page shows. The view answers with `messages` (a
 * refusal), `detail` (permissions, capacity), `error` (an internal error) or a message per field (a bad input).
 */
export const parseScheduleError = (errorData: unknown): ScheduleApiError => {
    const data: ApiErrorPayload = errorData && typeof errorData === "object" ? (errorData as ApiErrorPayload) : {};
    const fieldErrors: Record<string, string> = {};
    for (const field of SCHEDULE_FIELDS) {
        const message = flattenErrorMessage(data[field]);
        if (message) fieldErrors[field] = message;
    }
    const refusal = Array.isArray(data.messages)
        ? (data.messages as unknown[]).filter((m): m is string => typeof m === "string" && m.length > 0)
        : [];
    const code = typeof data.code === "string" ? data.code : undefined;
    const warnings = Array.isArray(data.warnings)
        ? (data.warnings as unknown[]).filter((m): m is string => typeof m === "string")
        : undefined;
    if (refusal.length > 0) return new ScheduleApiError(refusal, fieldErrors, code, data.plan ?? undefined, warnings);
    const explicit = flattenErrorMessage(data.detail) || flattenErrorMessage(data.error);
    if (explicit) return new ScheduleApiError([explicit], fieldErrors);
    if (Object.keys(fieldErrors).length > 0) {
        return new ScheduleApiError(["Some of the settings are not valid. Correct the marked fields."], fieldErrors);
    }
    return new ScheduleApiError([getPrimaryApiErrorMessage(data, GENERIC_SCHEDULE_ERROR)], fieldErrors);
};

export const scheduleContestants = async (
    contestId: number,
    navigationTaskId: number,
    payload: any
) => {
    const url = reverse("navigationtasks-schedule-contestants", contestId, navigationTaskId);
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
        },
        body: JSON.stringify(payload),
    });

    if (!response.ok) {
        // A gateway error or a crash page is not JSON: still say something.
        const errorData = await response.json().catch(() => ({}));
        throw parseScheduleError(errorData);
    }

    return response.json();
};

/** A request the server refused for who the user is: 401 or 403 (not signed in, or no permission). */
export class ApiAccessError extends Error {
    status: number;
    constructor(status: number, message: string) {
        super(message);
        this.name = "ApiAccessError";
        this.status = status;
    }
}

/** The contest's teams, each with its team in full (members, aircraft), in one request. */
export const fetchContestTeams = async (contestPk: number) => {
    const url = `${reverse("contestteams-list", contestPk)}?nested=true`;
    const response = await fetch(url);
    if (!response.ok) {
        throw new ApiAccessError(response.status, "Failed to fetch contest teams");
    }
    return response.json();
};

// organiserView: the organiser's own view, with hidden gates and tracker device ids (see competition-map/api.ts); the
// server gives anybody else the public view.
const withOrganiserView = (url: string, organiserView: boolean) => (organiserView ? `${url}?organiser_view=true` : url);

export const fetchNavigationTask = async (contestPk: number, navigationTaskPk: number, organiserView = false) => {
    const url = withOrganiserView(reverse("navigationtasks-detail", contestPk, navigationTaskPk), organiserView);
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) {
        throw new ApiAccessError(response.status, "Failed to fetch navigation task");
    }
    return response.json();
};

export const fetchContestant = async (contestId: number, navigationTaskId: number, contestantId: number, organiserView = false) => {
    const url = withOrganiserView(reverse("contestants-detail", contestId, navigationTaskId, contestantId), organiserView);
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) {
        throw new Error(`Failed to fetch contestant ${contestantId}`);
    }
    return response.json();
};

export const updateContestant = async (contestId: number, navigationTaskId: number, contestantId: number, payload: any) => {
    const url = reverse("contestants-detail", contestId, navigationTaskId, contestantId);
    const response = await fetch(url, {
        method: "PATCH",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
        body: JSON.stringify(payload),
    });

    if (!response.ok) {
        const errorData = await response.json();
        let errorMessage = "Failed to update contestant";
        if (errorData && typeof errorData === 'object') {
             const keys = Object.keys(errorData);
             if (keys.length > 0) {
                 const firstError = errorData[keys[0]];
                 if (Array.isArray(firstError)) {
                     errorMessage = `${keys[0]}: ${firstError[0]}`;
                 } else {
                     errorMessage = `${keys[0]}: ${firstError}`;
                 }
             }
        }
        throw new Error(errorMessage);
    }

    return response.json();
};

export const updateContestantDeclaration = async (
    contestId: number,
    navigationTaskId: number,
    contestantId: number,
    declarationPayload: any,
) => {
    return updateContestant(contestId, navigationTaskId, contestantId, {
        declaration_payload: declarationPayload,
    });
};

export const clearContestantDeclaration = async (contestId: number, navigationTaskId: number, contestantId: number) => {
    const url = reverse("contestants-clear-declaration", contestId, navigationTaskId, contestantId);
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
        },
    });

    if (!response.ok) {
        throw new Error("Failed to clear declaration");
    }

    return response.json();
};

export const deleteContestant = async (contestId: number, navigationTaskId: number, contestantId: number) => {
    const url = reverse("contestants-detail", contestId, navigationTaskId, contestantId);
    const response = await fetch(url, {
        method: "DELETE",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
        },
    });

    if (!response.ok) {
        throw new Error("Failed to delete contestant");
    }
};

export interface FlightRuleSettings {
    minutes_between_contestants_at_start?: number;
    minutes_between_contestants_at_finish?: number;
    minutes_for_aircraft_switch?: number;
    minutes_for_tracker_switch?: number;
    minutes_for_crew_switch?: number;
    tracker_lead_time_minutes?: number;
}

/**
 * The scheduler's own rules (start and finish intervals, overtaking, aircraft, crew and tracker switch times) tested against
 * the flights as they stand: the pairs that break one, with the reason in words. `contestant` limits it to that flight's pairs.
 */
export const checkFlightRules = async (
    contestId: number,
    navigationTaskId: number,
    settings: FlightRuleSettings,
    contestant?: number,
): Promise<{ conflicts: { contestants: number[]; message: string }[] }> => {
    const url = reverse("navigationtasks-check-flight-rules", contestId, navigationTaskId);
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken")!,
        },
        body: JSON.stringify({ ...settings, contestant }),
    });
    if (!response.ok) {
        throw new Error("Failed to check the flights against the scheduler's rules");
    }
    return response.json();
};
