export interface AccessStatus {
    tier_code: string;
    tier_label: string;
    source_type: string;
    source_id: number | null;
    contestant_limit: number | null;
    contestants_used: number;
    enforcement_mode: string;
    token_grant_id?: number | null;
    token_type_id?: number | null;
}

export interface AvailableTokenGrant {
    id: number;
    token_type: number;
    token_type_name: string;
    quantity_total: number;
    quantity_consumed: number;
    quantity_remaining: number;
}

export interface Contest {
    id: number;
    time_zone: string;
    navigationtask_set: NavigationTask[];
    navigation_task_count: number;
    contest_team_count: number;
    share_string: string;
    country_flag_url: string;
    country: string;
    registered: boolean;
    /** null when the contest has no location */
    latitude: number | null;
    longitude: number | null;
    is_editor: boolean;
    /** The "manage & delete" level, which removing a registered team needs. */
    can_delete?: boolean;
    organizing_club?: number | null;
    summary_score_sorting_direction: string;
    autosum_scores: boolean;
    overall_result_method?: 'sum_of_scores' | 'standings_points';
    standings_points_table?: number[];
    name: string;
    location: string;
    start_time: string;
    finish_time: string;
    is_public: boolean;
    is_featured: boolean;
    contest_website: string;
    header_image: string;
    logo: string;
    contest_teams: number[];
    has_open_tasks?: boolean;
    has_flown_contestants?: boolean;
    access_status?: AccessStatus;
    available_token_grants?: AvailableTokenGrant[];
    current_token_assignment?: {
        token_type_name: string;
        assigned_at: string;
        activated_at: string | null;
        expires_at: string | null;
        is_active_now: boolean;
    } | null;
    club_access_grants?: {
        tier_label: string;
        contestant_limit: number | null;
        task_type_groups: string[];
    }[];
    club_manager_memberships?: { email: string; role: string }[];
}

export interface Route {
    id: number;
    name: string;
    number_of_wayoints: number;
    route_length_nm: number;
    number_of_prohibited_zones: number;
    number_of_penalty_zones: number;
    has_landing_gate: boolean;
    has_takeoff_gate: boolean;
    number_of_photos: number;
}

export interface NavigationTask {
    pk: number;
    name: string;
    start_time: string;
    finish_time: string;
    tracking_link: string;
    task_subtype?: string | null;
    task_subtype_definition?: {
        key: string;
        display_name: string;
        coarse_family: string;
        coarse_family_label: string;
        // What the task type is shown under ("CIMA" for the CIMA tasks); older servers do not send it
        family_label?: string;
        requires_contestant_configuration: boolean;
    } | null;
    allow_self_management: boolean;
    simulator_policy?: 'not_allowed' | 'allowed' | 'simulator_only';
    future_contestants?: any[];
    contestant_set: ContestantResult[];
    score_sorting_direction: 'asc' | 'desc';
    /** How the task score is made (see utils/taskScore.ts); absent from older payloads. */
    scoring_model?: string | null;
    qmax_policy?: string | null;
    task_value?: number | null;
    scores_provisional?: boolean | null;
    scoring_explanation?: import('../../utils/taskScore').ScoringExplanation | null;
    qmax_absolute_reference?: number | null;
    score_scale?: number | null;
    score_measures?: Record<string, { symbol: string; unit: string; is_change: boolean }> | null;
    user_has_change_permission: boolean;
    calculation_delay_minutes?: number;
    contest: Contest;
    route: Route;
    flown_contestants_count: number;
    /** Everyone scheduled on the task, flown or not */
    contestant_count?: number;
    is_public: boolean;
    is_featured: boolean;
}

export interface MyContestTeam {
    id: number;
    air_speed: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id: string;
    contest: number;
    team: number;
    is_user_pilot: boolean; // Added property
}

export interface MyParticipatingContest {
    id: number;
    contest: Contest;
    team: Team;
    can_edit: boolean;
    air_speed: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id: string | null;
}

export interface Team {
    id: number;
    country_flag_url: string | null;
    aeroplane: Aeroplane;
    country: string;
    crew: Crew;
    club: Club;
    logo: string | null;
}

export interface Aeroplane {
    id: number;
    registration: string;
    colour: string;
    type: string;
    picture: string;
}

export interface Crew {
    id: number;
    member1: Person;
    member2: Person | null;
}

export interface Person {
    id: number;
    phone: string;
    first_name: string;
    last_name: string;
    email: string;
    creation_time: string;
    validated: boolean;
    app_aircraft_registration: string;
    picture: string;
    biography: string;
    country: string;
}

export interface ClubManagerMembership {
    id: number;
    user: number;
    user_email: string;
    role: string;
    is_active: boolean;
}

export interface Club {
    id: number;
    country_flag_url: string;
    country: string;
    name: string;
    logo: string;
    manager_memberships?: ClubManagerMembership[];
}

export interface TrackerIdDisplay {
    tracker: string;
    has_user: boolean;
}

export interface PaginatedContests {
    count: number;
    next: string | null;
    previous: string | null;
    results: Contest[];
}

export interface Aircraft {
    id: number;
    registration: string;
    colour: string;
    type: string;
    picture: string | null;
}

export interface Copilot {
    id: number;
    first_name: string;
    last_name: string;
    email: string;
    picture: string | null;
}

export interface ScheduleFlightPayload {
    starting_point_time: string;
    contest_team: number;
    adaptive_start: boolean;
    wind_speed: number;
    wind_direction: number;
    /** Real aircraft or flight simulator; the MSFS client and the phone apps are recognised by the server and need not send it. */
    flight_mode?: 'real' | 'simulator';
}

export interface RegisterTeamPayload {
    club_name: string;
    aircraft_registration: string;
    airspeed: number;
    copilot_id: number | null;
    contestId: number;
}

export interface ContestantTrack {
    id: number;
    contest_summary: number | null;
    score: number;
    current_state: string;
    current_leg: string;
    last_gate: string;
    last_gate_time_offset: number;
    passed_starting_gate: boolean;
    passed_finish_gate: boolean;
    calculator_finished: boolean;
    calculator_started: boolean;
    contestant: number;
    /** A quality task (utils/taskScore.ts): `score` is the task score, and these are what it is made from. */
    raw_quality?: number | null;
    quality_theoretical_maximum?: number | null;
    percentage_penalty?: number | null;
}

export interface ContestantResult {
    id: number;
    declaration_payload?: Record<string, any>;
    compiled_effective_route_payload?: Record<string, any>;
    gate_times: { [key: string]: string };
    scorecard_rules: any[];
    tracker_id_display: TrackerIdDisplay[];
    default_map_url: string;
    has_crossed_starting_line: boolean;
    team: Team;
    contestanttrack: ContestantTrack;
    adaptive_start: boolean;
    takeoff_time: string;
    minutes_to_starting_point: number;
    finished_by_time: string;
    air_speed: number;
    track_version: number;
    contestant_number: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id: string;
    tracker_start_time: string;
    competition_class_longform: string | null;
    competition_class_shortform: string | null;
    wind_speed: number;
    wind_direction: number;
    annotation_index: number;
    has_been_tracked_by_simulator: boolean;
}

export interface Contestant {
    id: number;
    contest_id: number;
    navigation_task: number;
    declaration_payload?: Record<string, any>;
    compiled_effective_route_payload?: Record<string, any>;
    gate_times: { [key: string]: string };
    scorecard_rules: any[];
    tracker_id_display: TrackerIdDisplay[];
    default_map_url: string;
    has_crossed_starting_line: boolean;
    adaptive_start: boolean;
    takeoff_time: string;
    minutes_to_starting_point: number;
    finished_by_time: string;
    air_speed: number;
    track_version: number;
    contestant_number: number;
    tracking_service: string;
    tracking_device: string;
    tracker_device_id: string;
    tracker_start_time: string;
    competition_class_longform: string | null;
    competition_class_shortform: string | null;
    wind_speed: number;
    wind_direction: number;
    annotation_index: number;
    has_been_tracked_by_simulator: boolean;
    team: Team;
    overlap_warnings?: string[];
    /** The own-flight lists (OwnFlightSerialiser) say what the pilot has to declare and where the flight order stands */
    declaration_status?: import('../pilot-declaration/types').DeclarationStatus;
    flight_order_status?: import('../pilot-declaration/types').FlightOrderStatus | null;
}

export interface OngoingNavigation {

    pk: number;

    name: string;

    start_time: string;

    finish_time: string;

    tracking_link: string;

    active_contestants: Contestant[];

    contest: Contest;

}



export interface ContestSummary {

    id: number;

    team: Team;

    points: number;

    contest: number;

}



export interface ContestResults {
    id: number;
    contestsummary_set: ContestSummary[];
    summary_score_sorting_direction: 'asc' | 'desc';
}
