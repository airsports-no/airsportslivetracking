import { Team } from '../mission-dashboard/types';

export interface TaskTemplateChoice {
    value: string;
    label: string;
    // Coarse family (e.g. "anr_corridor") and, if a CIMA subtype was picked, its specific key -
    // together these are what the create payload's task_subtype field and the per-family
    // parameter requirements (see navigationTaskFlow.requiredParameters) are keyed on.
    task_type: string;
    task_subtype: string;
    // The effective compatibility-ruleset key (task_subtype, or the family's legacy shim when
    // task_subtype is empty) - use this only for filtering the route picker, never for the
    // create payload.
    subtype_key: string;
}

export interface TaskTemplateGroup {
    group: string;
    // What to show for the group; absent in responses from a backend older than the label.
    group_label?: string;
    templates: TaskTemplateChoice[];
}

export interface TaskTemplatesResponse {
    groups: TaskTemplateGroup[];
    no_compatible_task_types_message: string | null;
}

export interface ScorecardChoice {
    shortcut_name: string;
    name: string;
    task_type: string[];
}

// Mirrors the write side of NavigationTaskEditableRoutReferenceSerialiser.
export interface NavigationTaskCreatePayload {
    name: string;
    start_time: string;
    finish_time: string;
    original_scorecard: string;
    editable_route: number;
    task_subtype?: string;
    task_config?: Record<string, unknown>;
    corridor_width?: number;
    rounded_corners?: boolean;
    display_background_map: boolean;
    display_secrets: boolean;
    minutes_to_starting_point: number;
    planning_time: number;
    minutes_to_landing: number;
    wind_speed: number;
    wind_direction: number;
    allow_self_management: boolean;
    simulator_policy: 'not_allowed' | 'allowed' | 'simulator_only';
    allow_observation_registration: boolean;
    show_live_score_in_app: boolean;
    calculation_delay_minutes: number;
    // CIMA tasks: what the raw points are divided by (the task type's own default when left out)
    qmax_policy?: string;
}

export interface NavigationTaskCreateResponse {
    id: number;
    warnings: string[];
}

// Mirrors the write side of AdminTeamRegistrationSerialiser. pilot/copilot's optional `picture`,
// and aeroplane.picture/club.logo, are only meaningful for a "create" selection - see
// PersonSearchOrCreate/AeroplaneSearchOrCreate/ClubSearchOrCreate - and are peeled off into
// separate multipart fields by api.registerTeam rather than sent inline (see there for why).
export interface AdminTeamRegistrationPayload {
    contest_team?: number;
    pilot: Record<string, unknown>;
    copilot: Record<string, unknown>;
    aeroplane: { registration: string; type?: string; colour?: string; picture?: File };
    club: { name: string; country?: string; logo?: File };
    air_speed: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id?: string;
}

/** What registering a team returns: the contest team, plus a non-blocking notice when tracking could not be set up now. */
export type RegisteredContestTeam = ContestTeamListItem & { tracking_notice?: string };

export interface ImportTeamsResult {
    imported: ContestTeamListItem[];
    /** Names of the teams that were already registered in the target contest and so were skipped. */
    already_registered: string[];
    /** Teams that could not be imported (for instance a pilot who is already in another team here). */
    not_imported: { team: string; reason: string }[];
}

export interface ContestTeamListItem {
    id: number;
    contest: number;
    team: Team;
    air_speed: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id: string | null;
}
