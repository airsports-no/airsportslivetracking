// Types for Navigation Task live competition map
import type { TaskScoring } from "../../utils/taskScore";

export interface Aeroplane {
  id: number;
  registration: string;
  colour: string | null;
  type: string | null;
  picture?: string | null;
}

export interface Member {
  id: number;
  first_name: string;
  last_name: string;
  email?: string;
  country?: string | null;
  picture?: string | null;
}

export interface Crew {
  id: number;
  member1: Member;
  member2?: Member | null;
}

export interface Club {
  id: number;
  country_flag_url?: string | null;
  country?: string | null;
  name: string;
  logo?: string | null;
}

export interface Team {
  id: number;
  aeroplane: Aeroplane;
  country: string | null;
  crew: Crew;
  club: Club;
  logo?: string | null;
}

export interface ContestantTrackSummary {
  id: number;
  contest_summary: number;
  score: number;
  current_state: string;
  current_leg: string | null;
  last_gate: string | null;
  last_gate_time_offset: number | null;
  passed_starting_gate: boolean;
  passed_finish_gate: boolean;
  calculator_finished: boolean;
  calculator_started: boolean;
  contestant: number;
  progress?: number;
  last_position_received_at?: number;
  /** A quality task (see utils/taskScore.ts): `score` is the task score P, and these are what it is made from. */
  raw_quality?: number | null;
  quality_start?: number | null;
  quality_theoretical_maximum?: number | null;
  percentage_penalty?: number | null;
  quality_breakdown?: Record<string, number>;
}

export interface TrackerDisplay {
  tracker: string;
  has_user: boolean;
}

export interface Contest {
    id: number;
    name: string;
    logo: string;
    country_flag_url?: string | null;
    country: string;
    start_time: string;
    finish_time: string;
    location: string;
    contest_website?: string;
}

export interface Waypoint {
  name: string;
  latitude: number;
  longitude: number;
  elevation: number;
  width: number;
  gate_line: [number, number][];
  gate_line_extended?: [number, number][];
  time_check: boolean;
  gate_check: boolean;
  end_curved: boolean;
  type: string;
  distance_next: number;
  distance_previous: number;
  bearing_next: number;
  bearing_from_previous: number;
  procedure_turn_points?: [number, number][];
  is_procedure_turn: boolean;
  is_steep_turn?: boolean;
  outer_corner_position?: any[];
}

export interface ProhibitedZone {
  id: number;
  name: string;
  type: 'prohibited' | 'penalty' | 'info' | 'gate' | 'duration_landing_area';
  path: [number, number][];
  tooltip_position?: [number, number];
}

export interface Photo {
  id: number;
  name: string;
  route: number;
  // Observation photos have none in the public data while the task hides secrets (the organiser's view has them)
  latitude?: number;
  longitude?: number;
  file: string | null;
  compiled_coordinates?: [number, number] | null;
  evidence_category?: string;
  target_kind?: string;
  is_decoy?: boolean;
  decoy_course?: number | null;
  // The organiser's own picture, not the generated satellite image
  uploaded?: boolean;
}

export interface RouteData {
  id: number;
  name: string;
  use_procedure_turns: boolean;
  rounded_corners: boolean;
  corridor_width: number;
  waypoints: Waypoint[];
  takeoff_gates: Waypoint[];
  landing_gates: Waypoint[];
  corridor_polygon?: { lat: number; lng: number }[];
  prohibited_set: ProhibitedZone[];
  photo_set: Photo[];
}

export interface GateScoreRule {
  gate_type: string;
  graceperiod_before: number;
  graceperiod_after: number;
  penalty_per_second: number;
  maximum_penalty: number;
  missed_penalty: number;
  missed_procedure_turn_penalty?: number;
  extended_gate_width?: number;
  bad_crossing_extended_gate_penalty?: number;
}

export interface Scorecard {
  gatescore_set: GateScoreRule[];
  task_type: string[];
  initial_score?: number;
  corridor_width?: number;
  corridor_outside_penalty?: number;
  corridor_grace_time?: number;
  corridor_maximum_penalty?: number;
  prohibited_zone_penalty?: number;
  penalty_zone_penalty_per_second?: number;
  penalty_zone_grace_time?: number;
  penalty_zone_maximum?: number;
  backtracking_bearing_difference?: number;
  backtracking_grace_time_seconds?: number;
  backtracking_penalty?: number;
  backtracking_maximum_penalty?: number;
  circle_radius_min_m?: number;
  circle_radius_max_m?: number;
}

export interface Contestant {
  id: number;
  contest_id: number;
  declaration_payload?: Record<string, any>;
  compiled_effective_route_payload?: Record<string, any>;
  team: Team;
  contestanttrack: ContestantTrackSummary;
  contestant_number: number;
  /** A generated test flight (display.services.test_flights): labelled where contestants are listed. */
  is_test_flight?: boolean;
  track_version: number;
  score_version: number;
  air_speed: number;
  wind_speed: number;
  wind_direction: number;
  gate_times?: Record<string, string>;
  /** Each gate of the route and how it went (the score data's gate_results, kept up to date by score_log messages). */
  gate_results?: GateResult[];
  default_map_url?: string;
  tracker_id_display?: TrackerDisplay[];
  playing_cards?: PlayingCardData[];
  navigation_task: NavigationTask;
  takeoff_time: string;
  tracker_start_time: string;
  first_position_time?: string | null;
  last_position_time?: string | null;
  finished_by_time: string;
  adaptive_start?: boolean;
  has_crossed_starting_line: boolean;
  progress?: number;
  last_position_received_at?: number;
  latest_emaillink?: { url: string; created_at: string };
  /** Own flights (the lists of my flights): what is to declare and where the flight order stands, see features/pilot-declaration */
  declaration_status?: import('../pilot-declaration/types').DeclarationStatus;
  flight_order_status?: import('../pilot-declaration/types').FlightOrderStatus | null;
  flight_order_path?: string | null;
  overlap_warnings?: string[];
  overlapping_tasks?: {
    // null for a task the viewer may not open (nothing is said about it)
    task_id: number | null;
    task_name: string | null;
    contest_id: number | null;
    reason: string;
    visible?: boolean;
  }[];
}

export interface NavigationTaskCatalogueTarget {
  name: string;
  coordinates: [number, number];
  // known_time_gate: a compulsory (timed) point of a turnpoint hunt (2.A6, 2.B2)
  kind?: "catalogue_turnpoint" | "circle_center_marker" | "circle_start_marker" | "circle_entry_marker" | "circle_exit_marker" | "unknown_leg_trigger" | "unknown_leg_connector_end" | "hidden_gate" | "known_time_gate";
  segment_name?: string;
  trigger_point_id?: string | null;
  branch_sequence?: number | null;
  connector_to_name?: string | null;
  is_unknown_leg_trigger?: boolean;
  // The leg into this point is curved in the route: the curve's control point ([lng, lat]), the point it starts from
  // and where that is ([lng, lat]; a hidden gate the contestant's view leaves out, possibly)
  curve_control?: [number, number];
  curve_from?: string | null;
  curve_start?: [number, number];
}

export interface NavigationTask extends TaskScoring {
  id: number;
  route: RouteData;
  task_catalogue_targets?: NavigationTaskCatalogueTarget[];
  scorecard: Scorecard;
  contestant_set: Contestant[];
  task_subtype?: string | null;
  /** False where a hidden gate's time never scores (2.A1): no required time is shown at hidden gates. */
  hidden_gates_timed?: boolean;
  task_config?: Record<string, any>;
  task_information?: {
    family_display_name: string;
    subtype_key?: string | null;
    subtype_display_name: string;
    objective: string;
    summary: string[];
    scoring: string[];
    penalties: string[];
    overrides: string[];
  };
  task_subtype_definition?: {
    key: string;
    display_name: string;
    coarse_family: string;
    requires_contestant_configuration: boolean;
  } | null;
  name: string;
  display_background_map: boolean;
  display_secrets: boolean;
  display_contestant_rank_summary: boolean;
  time_zone: string;
  contest: Contest;
  score_sorting_direction: "asc" | "desc";
  calculation_delay_minutes: number;
  user_has_change_permission: boolean;
  allow_self_management: boolean;
  allow_observation_registration: boolean;
  show_live_score_in_app: boolean;
  start_time: string;
  finish_time: string;
  tracking_link: string;
  pk: number;
  future_contestants: any[];
}

export interface TrackPosition {
  time: string; // ISO string
  latitude: number;
  longitude: number;
  speed?: number;
  course?: number;
  altitude?: number;
  progress?: number;
  interpolated?: boolean;
}

export interface PaginatedTrackResponse {
  next: string | null;
  previous: string | null;
  results: TrackPosition[];
}

export interface ScoreAnnotation {
  id: number;
  time: string;
  latitude: number;
  longitude: number;
  message: string;
  gate: string;
  gate_type: string;
  type: "anomaly" | "information" | string;
  contestant: number;
  score_log_entry: number | null;
}

export interface PhotoObservation {
  id: number;
  contestant: number;
  photo: number | null;
  photo_name: string;
  time: string;
  latitude: number;
  longitude: number;
  scored: boolean;
  // "ok", "out_of_track", "map_scale_unknown" or "no_route"
  status: string;
  score_fraction: number;
  // Change to the contestant's score caused by this observation
  points: number;
  // Left out of the public data while the task hides secrets (they give the photo's position away)
  error_m?: number | null;
  error_mm?: number | null;
  metres_per_mm?: number | null;
  projected_latitude?: number | null;
  projected_longitude?: number | null;
  photo_projected_latitude?: number | null;
  photo_projected_longitude?: number | null;
}

export interface ScoreLogEntry {
  id: number;
  time: string;
  gate: string;
  message: string;
  string: string;
  points: number;
  planned?: string | null;
  actual?: string | null;
  offset_string?: string | null;
  type: "anomaly" | "information" | string;
  contestant: number;
  /** "penalty", "achievement" or "percentage_penalty"; blank for entries from before the kinds existed. */
  score_kind?: string | null;
  score_type?: string | null;
}

/** One gate of a contestant's route and how it went (display/services/gate_results.py). */
export interface GateResult {
  gate: string;
  type: string;
  /** Whether the gate's crossing time scores (not a 2.A1 hidden gate): only then has it a required time and an offset. */
  time_check: boolean;
  /** A secret or unknown-leg gate: shown only where the task shows secrets and the viewer has them on. */
  hidden: boolean;
  /** The required time; null at a gate whose time does not score (time_check false). */
  planned: string | null;
  actual: string | null;
  /** Crossing minus required time at a gate with a time check, in seconds (positive is late). */
  offset_seconds: number | null;
  missed: boolean;
  points: number;
}

/** A contestant crossing (or missing) a timed gate, for the map's notice at the gate. */
export interface CrossingEvent {
  key: string;
  contestantId: number;
  gate: string;
  /** Crossing minus required time, in seconds (positive is late). */
  offsetSeconds: number;
  missed: boolean;
}

export interface ContestantScoreData {
  contestant_id: number;
  positions: TrackPosition[];
  annotations: ScoreAnnotation[];
  score_log_entries: ScoreLogEntry[];
  gate_scores: { id: number; gate: string; points: number; contestant: number }[];
  gate_results?: GateResult[];
  contestant_track: ContestantTrackSummary;
  playing_cards?: PlayingCardData[];
}

/** A card of a poker run's hand. `time` is when it was dealt (the gate crossing); null for cards dealt before that was recorded. */
export interface PlayingCardData {
  card?: string;
  rank?: string;
  suit?: string;
  id?: number;
  waypoint?: string;
  card_string?: string;
  card_value?: string;
  card_suit?: string;
  time?: string | null;
}

export interface GateArrowData {
  waypoint_name: string;
  seconds_to_planned_crossing: number;
  estimated_crossing_offset: number; // seconds (+/-)
  estimated_score: number;
  final: boolean;
  missed: boolean;
  expected_time?: string; // the gate's required time (older servers: absent)
  position_time?: string; // time of the position the estimate was made from (older servers: absent)
  received_at?: number; // browser time (epoch ms) the message arrived, set by useCompetitionData
}

export interface DangerData {
  accumulated_score: number;
  danger_level: number; // 0-100
}

export type LiveTrackMessage =
  | { type: "current_time"; data: string }
  | { type: "contestant"; data: string } // JSON string of contestant
  | { type: "contestant_delete"; data: string }
  | { type: "position"; data: string } // JSON string of position payload incl. contestant_id
  | { type: "gate_distance_and_estimate"; data: string } // JSON string of GateArrowData & contestant_id
  | { type: "danger_level"; data: string } // JSON string of DangerData & contestant_id
  | { type: string; data: string }; // fallback

