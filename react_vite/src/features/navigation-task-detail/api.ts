import { reverse } from '../../urls';
import { getCookie } from '../../utils/csrf';

type ErrorMessage = string | string[];

async function getErrorMessages(response: Response): Promise<ErrorMessage> {
  try {
    const errorData = await response.json();
    if (Array.isArray(errorData) && errorData.every((item) => typeof item === 'string')) {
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

export type NavigationTaskVisibility = 'public' | 'private';

export async function fetchRunningCalculators(navigationTaskId: number): Promise<[number, boolean][]> {
  const url = reverse('navigationtask_getrunningcalculators', navigationTaskId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch calculator running status: ${errorMessages}`);
  }
  return response.json();
}

async function postContestantAction(
  actionUrlName: string,
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  failureVerb: string
): Promise<void> {
  const url = reverse(actionUrlName, contestId, navigationTaskId, contestantId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to ${failureVerb}: ${errorMessages}`);
  }
}

export const terminateCalculator = (contestId: number, navigationTaskId: number, contestantId: number) =>
  postContestantAction('contestants-terminate', contestId, navigationTaskId, contestantId, 'stop the calculator');

export const restartCalculator = (contestId: number, navigationTaskId: number, contestantId: number) =>
  postContestantAction('contestants-restart', contestId, navigationTaskId, contestantId, 'restart the calculator');

export const resetCalculator = (contestId: number, navigationTaskId: number, contestantId: number) =>
  postContestantAction('contestants-reset', contestId, navigationTaskId, contestantId, 'reset the calculator');

export const recalculateTrack = (contestId: number, navigationTaskId: number, contestantId: number) =>
  postContestantAction('contestants-recalculate-track', contestId, navigationTaskId, contestantId, 'recalculate the live track');

export async function deleteContestant(contestId: number, navigationTaskId: number, contestantId: number): Promise<void> {
  const url = reverse('contestants-detail', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, { method: 'DELETE', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to delete contestant: ${errorMessages}`);
  }
}

export async function recalculateWithStartTime(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  startingPointTime: string
): Promise<{ id: number }> {
  const url = reverse('contestants-recalculate-with-start-time', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ starting_point_time: startingPointTime }),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to recalculate with a new start time: ${errorMessages}`);
  }
  return response.json();
}

export interface GpxUploadResult {
  // Only when the import leaves points of the file out: says how many and why, in plain words
  warning?: string;
}

export async function uploadGpxTrack(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  trackFile: File
): Promise<GpxUploadResult> {
  const url = reverse('contestants-gpx-track', contestId, navigationTaskId, contestantId);
  // Multipart so the file is not counted against Django's JSON/body memory limit.
  // Do not set Content-Type: the browser adds the multipart boundary.
  const formData = new FormData();
  formData.append('track_file', trackFile);
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'X-CSRFToken': getCookie('csrftoken')! },
    body: formData,
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to upload GPX track: ${errorMessages}`);
  }
  return response.json();
}

export interface AdministrativePenaltyCategory {
  gate: string;
  default_reason: string;
  category: string;
  label: string;
}

export interface GateTimesResponse {
  rendered_waypoints: string[];
  distances: Record<string, number>;
  total_distance: number;
  log: Record<string, { pk: number; text: string; points?: number; score_kind?: string; score_type?: string }[]>;
  planned_times: Record<string, string>;
  actual_times: Record<string, string>;
  can_apply_quarantine_penalty: boolean;
  /** How the task score is made (utils/taskScore.ts); absent from older servers. */
  scoring_model?: string;
  qmax_policy?: string;
  /** The absolute policy's fixed scale; null where the task score is Q itself (the circle). */
  qmax_absolute_reference?: number | null;
  task_value?: number;
  /** The score types whose entries are a measure (V, S) and not points of Q; see utils/taskScore.ts. */
  score_measures?: Record<string, { symbol: string; unit: string; is_change: boolean }>;
  administrative_penalty_categories: Record<string, AdministrativePenaltyCategory>;
  compiled_fuel_review: {
    declared_endurance_minutes?: number;
    fuel_deadline?: string;
    duration_residual_fuel_required?: boolean;
  } | null;
}

export async function fetchGateTimes(contestId: number, navigationTaskId: number, contestantId: number): Promise<GateTimesResponse> {
  const url = reverse('contestants-gate-times', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch gate times: ${errorMessages}`);
  }
  return response.json();
}

export async function removeScoreLogEntry(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  entryPk: number
): Promise<void> {
  const url = reverse('contestants-remove-score-log-entry', contestId, navigationTaskId, contestantId, entryPk);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to remove score log entry: ${errorMessages}`);
  }
}

export interface PlayingCardEntry {
  id: number;
  card: string;
  waypoint_name: string | null;
  waypoint_index: number;
}

export interface PlayingCardsResponse {
  cards: PlayingCardEntry[];
  current_relative_score: string;
  current_hand: string;
}

export async function fetchPlayingCards(
  contestId: number,
  navigationTaskId: number,
  contestantId: number
): Promise<PlayingCardsResponse> {
  const url = reverse('contestants-playing-cards', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch playing cards: ${errorMessages}`);
  }
  return response.json();
}

export async function assignPlayingCard(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  payload: { waypoint_index: number; card: string }
): Promise<void> {
  const url = reverse('contestants-assign-playing-card', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to assign playing card: ${errorMessages}`);
  }
}

export async function removePlayingCard(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  cardPk: number
): Promise<void> {
  const url = reverse('contestants-remove-playing-card', contestId, navigationTaskId, contestantId, cardPk);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to remove playing card: ${errorMessages}`);
  }
}

export async function applyQuarantinePenalty(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  payload: { points: number; reason: string; category: string; percentage?: number }
): Promise<void> {
  const url = reverse('contestants-apply-quarantine-penalty', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to apply penalty: ${errorMessages}`);
  }
}

export async function shareNavigationTask(
  contestId: number,
  navigationTaskId: number,
  visibility: NavigationTaskVisibility
): Promise<{ visibility: NavigationTaskVisibility }> {
  const url = reverse('navigationtasks-share', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify({ visibility }),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to update sharing: ${errorMessages}`);
  }
  return response.json();
}

async function postNavigationTaskAction(
  actionUrlName: string,
  contestId: number,
  navigationTaskId: number,
  failureVerb: string
): Promise<Response> {
  const url = reverse(actionUrlName, contestId, navigationTaskId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to ${failureVerb}: ${errorMessages}`);
  }
  return response;
}

/** What Clear contestants did: how many flights it deleted, and the flown ones it kept, named with the reason. */
export interface ClearContestantsResult {
  deleted: number;
  kept: { id: number; label: string; reason: string }[];
}

/** Deletes the task's flights that have not flown; with includeFlown every flight, flown ones with their tracks and scores. */
export async function clearContestants(
  contestId: number,
  navigationTaskId: number,
  includeFlown = false
): Promise<ClearContestantsResult> {
  const url = reverse('navigationtasks-remove-contestants', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ include_flown: includeFlown }),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to clear the contestants: ${errorMessages}`);
  }
  const body = await response.json();
  return { deleted: body.deleted ?? 0, kept: body.kept ?? [] };
}

/** What a reload of the route did: reloaded is false when the editable route gave no route and the old one was kept. */
export interface RouteReloadResult {
  reloaded: boolean;
  number_of_waypoints: number | null;
  route_length_nm: number | null;
}

export const refreshEditableRoute = async (contestId: number, navigationTaskId: number): Promise<RouteReloadResult> => {
  const response = await postNavigationTaskAction(
    'navigationtasks-refresh-editable-route',
    contestId,
    navigationTaskId,
    'reload the route'
  );
  return response.json();
};

export async function deleteNavigationTask(contestId: number, navigationTaskId: number): Promise<void> {
  const url = reverse('navigationtasks-detail', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'DELETE', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to delete navigation task: ${errorMessages}`);
  }
}

export interface NavigationTaskDetailsUpdate {
  name?: string;
  start_time?: string;
  finish_time?: string;
  display_background_map?: boolean;
  display_secrets?: boolean;
  minutes_to_starting_point?: number;
  planning_time?: number;
  minutes_to_landing?: number;
  wind_speed?: number;
  wind_direction?: number;
  allow_self_management?: boolean;
  allow_observation_registration?: boolean;
  simulator_policy?: 'not_allowed' | 'allowed' | 'simulator_only';
  show_live_score_in_app?: boolean;
  calculation_delay_minutes?: number;
  notify_managers_on_start?: boolean;
  notify_managers_on_finish?: boolean;
  /** 2.A1 only: Tmax in seconds, null for no limit. */
  curve_navigation_tmax_seconds?: number | null;
}

export async function updateNavigationTaskDetails(
  contestId: number,
  navigationTaskId: number,
  payload: NavigationTaskDetailsUpdate
): Promise<void> {
  const url = reverse('navigationtasks-update-details', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to update navigation task details: ${errorMessages}`);
  }
}

export interface FlightOrderConfiguration {
  id: number;
  document_size: string;
  include_turning_point_images: boolean;
  map_include_meridians_and_parallels_lines: boolean;
  map_include_openaip_overlay: boolean;
  map_dpi: number;
  map_zoom_level: number;
  map_orientation: string;
  map_scale: number;
  map_source: string;
  map_include_annotations: boolean;
  map_include_contestant_declarations: boolean;
  map_plot_track_between_waypoints: boolean;
  map_line_width: number;
  map_minute_mark_line_width: number;
  map_line_colour: string;
  turning_point_photos_meters_across: number;
  turning_point_photos_zoom_level: number;
  unknown_leg_photos_meters_across: number;
  unknown_leg_photos_zoom_level: number;
  photos_meters_across: number;
  photos_zoom_level: number;
  randomize_observation_photos: boolean;
}

export async function fetchFlightOrderConfiguration(
  contestId: number,
  navigationTaskId: number
): Promise<FlightOrderConfiguration> {
  const url = reverse('navigationtasks-flight-order-configuration', contestId, navigationTaskId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch flight order configuration: ${errorMessages}`);
  }
  return response.json();
}

export async function updateFlightOrderConfiguration(
  contestId: number,
  navigationTaskId: number,
  payload: Partial<FlightOrderConfiguration>
): Promise<FlightOrderConfiguration> {
  const url = reverse('navigationtasks-update-flight-order-configuration', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to update flight order configuration: ${errorMessages}`);
  }
  return response.json();
}

export interface MapSourceOption {
  key: string;
  label: string;
  min_zoom: number;
  max_zoom: number;
  default_zoom: number;
  origin: 'builtin' | 'user_upload';
}

// Scoped to this navigation task's route (and the requesting user's uploaded maps) - mirrors the
// classic update_flight_order_configurations view's
// get_available_map_source_definitions_for_navigation_task call, unlike a flat/static map source
// list.
export async function fetchMapSourceOptions(contestId: number, navigationTaskId: number): Promise<MapSourceOption[]> {
  const url = reverse('navigationtasks-map-source-options', contestId, navigationTaskId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch map source options: ${errorMessages}`);
  }
  return response.json();
}

export interface GenerateMapPayload {
  size: string;
  orientation: string;
  plot_track_between_waypoints: boolean;
  include_meridians_and_parallels_lines: boolean;
  scale: number;
  map_source: string;
  include_openaip_overlay: boolean;
  zoom_level: number;
  dpi: number;
  line_width: number;
  colour: string;
}

export interface GenerateMapResponse {
  status_check_url: string;
}

export async function generateNavigationTaskMap(
  contestId: number,
  navigationTaskId: number,
  payload: GenerateMapPayload
): Promise<GenerateMapResponse> {
  const url = reverse('navigationtasks-generate-map', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to start map generation: ${errorMessages}`);
  }
  return response.json();
}

export interface MapGenerationStatus {
  status: 'pending' | 'complete' | 'error';
  url?: string;
  warning?: string;
  message?: string;
}

// The classic check_map_generation_status view (views.py) - a plain JSON endpoint, not part of
// the DRF router, but reused as-is since its polling contract (pending/complete/error) needs no
// changes for this REST-triggered generation to work.
export async function fetchMapGenerationStatus(statusCheckUrl: string): Promise<MapGenerationStatus> {
  const response = await fetch(statusCheckUrl, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    throw new Error('Failed to check map generation status');
  }
  return response.json();
}

export interface SpeedMapsPayload {
  /** Air speeds in knots, one map each */
  speeds: number[];
  wind_speed: number;
  wind_direction: number;
}

/** Starts the one-PDF set of the flight order's map for each speed in the wind, made in the background. */
export async function generateSpeedMaps(
  contestId: number,
  navigationTaskId: number,
  payload: SpeedMapsPayload
): Promise<GenerateMapResponse> {
  const url = reverse('navigationtasks-generate-speed-maps', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders(), body: JSON.stringify(payload) });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to start the maps: ${errorMessages}`);
  }
  return response.json();
}

/** Starts the one-PDF set of the turning point images and observation photos, made in the background. */
export async function generateTaskImages(contestId: number, navigationTaskId: number): Promise<GenerateMapResponse> {
  const url = reverse('navigationtasks-generate-task-images', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to start the images: ${errorMessages}`);
  }
  return response.json();
}

const GENERATION_POLL_INTERVAL_MS = 2000;
const GENERATION_POLL_RETRY_AFTER_ERROR_MS = 5000;

/**
 * Waits for a document that is made in the background: asks for its status until it is complete or has failed and
 * returns that (a failed one as an error). Resolves with null if isCancelled says so meanwhile (the dialog was closed).
 */
export async function waitForGeneratedPdf(
  statusCheckUrl: string,
  isCancelled: () => boolean = () => false,
  sleep: (milliseconds: number) => Promise<void> = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds))
): Promise<MapGenerationStatus | null> {
  while (!isCancelled()) {
    let status: MapGenerationStatus;
    try {
      status = await fetchMapGenerationStatus(statusCheckUrl);
    } catch {
      // A failed request is tried again
      await sleep(GENERATION_POLL_RETRY_AFTER_ERROR_MS);
      continue;
    }
    if (status.status === 'complete') return status;
    // A failure the server reports ends the wait
    if (status.status === 'error') throw new Error(status.message || 'Generation failed');
    await sleep(GENERATION_POLL_INTERVAL_MS);
  }
  return null;
}

export async function quickAddContestant(
  contestId: number,
  navigationTaskId: number,
  payload: { contest_team: number; starting_point_time: string; adaptive_start: boolean }
): Promise<{ id: number }> {
  const url = reverse('navigationtasks-quick-add-contestant', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to add contestant: ${errorMessages}`);
  }
  return response.json();
}

export interface ContestTeamOption {
  id: number;
  air_speed: number;
  tracking_service: string;
  tracking_device: string;
  tracker_device_id: string | null;
  team: {
    id: number;
    crew: { member1: PersonNameLike; member2: PersonNameLike | null };
    aeroplane: { registration: string };
  };
}

interface PersonNameLike {
  first_name: string;
  last_name: string;
}

// Reuses the same contests-teams action the (already-built) contest-management feature's team
// list uses - it nests full crew/aeroplane data, unlike ContestTeamViewSet's plain contestteams
// list action (ContestTeamSerialiser leaves `team` as a bare id).
export async function fetchContestTeams(contestId: number): Promise<ContestTeamOption[]> {
  const url = reverse('contests-teams', contestId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch contest teams: ${errorMessages}`);
  }
  return response.json();
}

export interface BatchUpdateContestantsPayload {
  contestant_ids: number[];
  update_wind?: boolean;
  wind_speed?: number;
  wind_direction?: number;
  shift_times?: boolean;
  time_shift_minutes?: number;
}

export interface BatchUpdateContestantsResult {
  updated: number;
  /** Flights that may not be changed (started, or the calculator is running), named with the reason. */
  skipped?: { id: number; label: string; reason: string }[];
  notes?: string[];
}

export function batchRefusalMessage(body: unknown): string | null {
  if (!body || typeof body !== 'object') return null;
  const data = body as Record<string, unknown>;
  if (typeof data.detail === 'string') return data.detail;
  const parts: string[] = [];
  for (const value of Object.values(data)) {
    if (Array.isArray(value)) parts.push(...value.filter((item): item is string => typeof item === 'string'));
    else if (typeof value === 'string') parts.push(value);
  }
  return parts.length > 0 ? parts.join(' ') : null;
}

export async function batchUpdateContestants(
  contestId: number,
  navigationTaskId: number,
  payload: BatchUpdateContestantsPayload
): Promise<BatchUpdateContestantsResult> {
  const url = reverse('navigationtasks-batch-update-contestants', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    // A refused batch answers {detail, messages}; invalid input answers {non_field_errors: [...]} or a message per field
    const body = await response.json().catch(() => null);
    const refusal = batchRefusalMessage(body);
    if (refusal) throw new Error(refusal);
    throw new Error(`Failed to batch-update contestants: ${response.statusText}`);
  }
  return response.json();
}

export interface ContestantEditDetail {
  contestant_number: number;
  team: {
    id: number;
    crew: { member1: PersonNameLike; member2: PersonNameLike | null };
    aeroplane: { registration: string };
  };
  tracking_service: string;
  tracking_device: string;
  tracker_device_id: string | null;
  takeoff_time: string;
  adaptive_start: boolean;
  tracker_start_time: string;
  finished_by_time: string;
  minutes_to_starting_point: number;
  air_speed: number;
  wind_direction: number;
  wind_speed: number;
  schedule_locked: boolean;
  has_locked_absolute_declaration: boolean;
}

// GET contestants-detail returns the nested-team serialiser (team.id is the underlying Team pk,
// which is what the flat ContestantSerialiser's own `team` field expects on write) - this is the
// same REST resource ContestantActionsMenu's other per-contestant actions already use.
export async function fetchContestantDetail(
  contestId: number,
  navigationTaskId: number,
  contestantId: number
): Promise<ContestantEditDetail> {
  // The organiser's view: the edit form shows the tracker device id, which the public view leaves out
  const url = `${reverse('contestants-detail', contestId, navigationTaskId, contestantId)}?organiser_view=true`;
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to fetch contestant: ${errorMessages}`);
  }
  return response.json();
}

export interface ContestantFormPayload {
  contestant_number: number;
  team: number;
  tracking_service: string;
  tracking_device: string;
  tracker_device_id: string;
  takeoff_time: string;
  adaptive_start: boolean;
  tracker_start_time: string;
  finished_by_time: string;
  minutes_to_starting_point: number;
  air_speed: number;
  wind_direction: number;
  wind_speed: number;
}

interface ContestantSaveResult {
  overlap_warnings: string[];
}

export async function createContestant(
  contestId: number,
  navigationTaskId: number,
  payload: ContestantFormPayload
): Promise<ContestantSaveResult> {
  const url = reverse('contestants-list', contestId, navigationTaskId);
  const response = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to create contestant: ${errorMessages}`);
  }
  return response.json();
}

// PUT (not PATCH): a full, non-partial update, matching the classic ContestantForm's
// replace-the-whole-record semantics - see ContestantViewSet.update()/
// update_contestant_with_related_state, which only re-derives tracking defaults from the
// team's ContestTeam registration on a non-partial update.
export async function updateContestant(
  contestId: number,
  navigationTaskId: number,
  contestantId: number,
  payload: ContestantFormPayload
): Promise<ContestantSaveResult> {
  const url = reverse('contestants-detail', contestId, navigationTaskId, contestantId);
  const response = await fetch(url, {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to update contestant: ${errorMessages}`);
  }
  return response.json();
}

export interface DuplicateTaskOptions {
  name: string;
  start_time: string;
  finish_time: string;
  contest: number;
  editable_route: number | null;
  contests: { id: number; name: string; start_time: string }[];
  routes: { id: number; name: string; compatible: boolean; reasons: string[] }[];
}

export interface DuplicateTaskRequest {
  contest: number;
  name: string;
  editable_route: number;
  start_time: string;
  finish_time: string;
}

export async function fetchDuplicateTaskOptions(contestId: number, navigationTaskId: number): Promise<DuplicateTaskOptions> {
  const url = reverse('navigationtasks-duplicate-options', contestId, navigationTaskId);
  const response = await fetch(url, { headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to load the duplicate options: ${errorMessages}`);
  }
  return response.json();
}

export async function duplicateNavigationTask(
  contestId: number,
  navigationTaskId: number,
  payload: DuplicateTaskRequest
): Promise<{ id: number; contest: number; name: string; warnings: string[] }> {
  const url = reverse('navigationtasks-duplicate', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders(), body: JSON.stringify(payload) });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to duplicate the task: ${errorMessages}`);
  }
  return response.json();
}

// --- Test flights (display.services.test_flights) ---

export interface TestFlightParameter {
  name: string;
  label: string;
  type: string;
  default: string | number | boolean | null;
  choices?: string[];
  unit?: string;
  /** Inclusive limits of a numeric parameter */
  min?: number;
  max?: number;
  help?: string;
}

export interface TestFlightErrorDefinition {
  key: string;
  label: string;
  description: string;
  parameters: TestFlightParameter[];
}

export type TestFlightState = 'queued' | 'calculator_running' | 'scored' | 'failed';

export interface TestFlightStatus {
  kind: string;
  contestant_id: number;
  contestant_number: number;
  name: string;
  state: TestFlightState;
  score: number | null;
  /** For a failed flight: a sentence saying so */
  failure?: string | null;
  takeoff_time?: string | null;
}

export interface TestFlightsInfo {
  family: string;
  errors: TestFlightErrorDefinition[];
  gates: { timed: string[]; gates: string[]; points: string[] };
  defaults: { start_time: string; start_time_note?: string | null; air_speed: number };
  flights: TestFlightStatus[];
}

export interface TestFlightsRequest {
  perfect: boolean;
  with_errors: boolean;
  errors: Record<string, string | number | boolean | null>[];
  start_time: string | null;
  air_speed: number | null;
}

export interface TestFlightsCreated {
  /** One plain sentence for the organiser: how many flights were made, when (in the contest's time zone) and how fast */
  summary?: string;
  seed: number;
  start_time: string;
  start_time_requested?: string | null;
  air_speed: number;
  notes: string[];
  flights: {
    kind: string;
    contestant_id: number;
    contestant_number: number;
    name: string;
    /** Technical details of the generated flight (task type, seed, gate times): not shown to the organiser */
    choices: string[];
    /** What the flight does, in plain lines for the organiser */
    summary?: string[];
    notes: string[];
    declaration_created?: boolean;
  }[];
  status: TestFlightStatus[];
}

export async function fetchTestFlights(contestId: number, navigationTaskId: number): Promise<TestFlightsInfo> {
  const url = reverse('navigationtasks-test-flights', contestId, navigationTaskId);
  const response = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to load the test flights: ${errorMessages}`);
  }
  return response.json();
}

/** Rejects with the server's own `detail` as the message (it says what is wrong with the request). */
export async function createTestFlights(
  contestId: number,
  navigationTaskId: number,
  payload: TestFlightsRequest
): Promise<TestFlightsCreated> {
  const url = reverse('navigationtasks-test-flights', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'POST', headers: getAuthHeaders(), body: JSON.stringify(payload) });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(Array.isArray(errorMessages) ? errorMessages.join(' ') : errorMessages);
  }
  return response.json();
}

export async function removeTestFlights(contestId: number, navigationTaskId: number): Promise<{ deleted: number }> {
  const url = reverse('navigationtasks-test-flights', contestId, navigationTaskId);
  const response = await fetch(url, { method: 'DELETE', headers: getAuthHeaders() });
  if (!response.ok) {
    const errorMessages = await getErrorMessages(response);
    throw new Error(`Failed to remove the test flights: ${errorMessages}`);
  }
  return response.json();
}
