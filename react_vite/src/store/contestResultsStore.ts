import { create } from 'zustand';
import { reverse } from '../urls';
import { getCookie } from '../utils/csrf';
import type { TaskScoring } from '../utils/taskScore';

// DRF's default exception handler serializes a bare ValidationError("some string") (e.g.
// TaskViewSet/TaskTestViewSet's "linked to a navigation task" guards) as a JSON array of
// strings, not {"detail": ...} - without this, those specific, helpful messages were being
// discarded in favor of a generic "Failed to save task"/"Failed to save test".
async function getErrorMessage(response: Response): Promise<string> {
  try {
    const errorData = await response.json();
    if (Array.isArray(errorData) && errorData.every((item) => typeof item === 'string')) {
      return errorData.join(' ');
    } else if (typeof errorData === 'object' && errorData !== null && 'detail' in errorData) {
      return String(errorData.detail);
    }
    return JSON.stringify(errorData);
  } catch {
    return response.statusText;
  }
}

export interface ContestSummary {
  id: number;
  team_name: string;
  total_score: number;
  rank: number;
  [key: string]: any;
}

export interface TeamTestScore {
  id: number;
  team: number;
  task_test: number;
  points: number;
  [key: string]: any;
}

export interface TaskSummaryEntry {
  id: number;
  team: number;
  task: number;
  points: number;
  [key: string]: any;
}

export interface Task {
  id: number;
  name: string;
  heading: string;
  weight: number;
  autosum_scores: boolean;
  summary_score_sorting_direction: string;
  index: number;
  tasksummary_set: TaskSummaryEntry[];
  tasktest_set: Test[];
  contest: number;
}

export interface Test {
  id: number;
  name: string;
  heading: string;
  weight: number;
  sorting: string;
  index: number;
  task: number;
  navigation_task: number | null;
  navigation_task_link: string | null;
  teamtestscore_set: TeamTestScore[];
  /**
   * How the score of a test linked to a navigation task is made (the same fields as the live map reads, and the teams
   * that did not fly); null for a test that is not linked, absent from older servers.
   */
  scoring?: (TaskScoring & { not_flown_team_ids?: number[] | null }) | null;
}

export interface ContestTeam {
  id: number;
  name: string;
}

export interface ContestResults {
  summary_score_sorting_direction: string;
  autosum_scores?: boolean;
  /** 'sum_of_scores' (default, absent from older servers) or 'standings_points' */
  overall_result_method?: string;
  /** Places and points per task when the overall result is made from standings points, else null */
  standings_points?: {
    points_table: number[];
    ranks: Record<string, number>;
    tasks: Record<string, Record<string, { place: number; points: number }>>;
  } | null;
  contestsummary_set: ContestSummary[];
  task_set: Task[];
  contest_teams: ContestTeam[];
  name: string;
  [key: string]: any;
}

export interface ScoreUpdateMessage {
  type: 'score.update';
  test_score: TeamTestScore | null;
  task_summary: TaskSummaryEntry | null;
  contest_summary: ContestSummary | null;
  task_test_id?: number;
  team_id?: number;
}

export interface ContestResultsState {
  contestId: number | null;
  results: ContestResults | null;
  loading: boolean;
  error: string | null;
  // Separate from `error` on purpose: `error` drives ContestResultsTable's full-page
  // "Error: ..." replacement (see the crash report this was added for - a websocket
  // disconnect used to call setError, blanking the whole page, with nothing ever clearing it
  // even after the socket successfully reconnected). Live-update connectivity is a much
  // smaller concern than "the fetch that loaded this page failed" and must never hide the
  // table - useContestResultsWebSocket only ever touches this field, never `error`.
  wsConnected: boolean;
  // Whether the viewer may change the contest (edit controls). Not part of `results`: those are cached by the CDN and
  // the same for everyone, so this comes from the uncached contests/<id>/my_permissions/.
  canChangeContest: boolean;
  // The contest the loaded `results` and `canChangeContest` belong to: the page shows edit controls only when both
  // belong to the contest it is showing (see canEditContest), so a late answer for the contest shown before can never
  // put edit controls on the wrong results
  resultsContestId: number | null;
  permissionContestId: number | null;

  fetchResults: (id: number) => Promise<void>;
  fetchPermissions: (id: number) => Promise<void>;
  setContestId: (id: number) => void;
  setResults: (results: ContestResultsState['results']) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  setWsConnected: (connected: boolean) => void;
  /** `contestId`: the contest whose socket the message came from; a message for another contest is ignored */
  applyRealtimeMessage: (message: any, contestId?: number | null) => void;
  scheduleScoringRefresh: () => void;
  createOrUpdateTask: (contestId: number, task: Task) => Promise<void>;
  createOrUpdateTest: (contestId: number, taskId: number, test: Test) => Promise<void>;
  deleteTask: (contestId: number, taskId: number) => Promise<void>;
  deleteTest: (contestId: number, testId: number) => Promise<void>;
  deleteTeamResults: (contestId: number, teamId: number) => Promise<void>;
}

export const upsertById = <T extends { id: number }>(items: T[], item: T): T[] => {
  const index = items.findIndex((entry) => entry.id === item.id);
  if (index === -1) {
    return [...items, item];
  }

  const next = [...items];
  next[index] = item;
  return next;
};

export const mergeTaskWithExistingCollections = (incomingTask: any, existingTask?: Task): Task => ({
  ...(existingTask || {}),
  ...incomingTask,
  tasksummary_set: existingTask?.tasksummary_set || [],
  tasktest_set: existingTask?.tasktest_set || [],
});

export const mergeContestSummaryUpdate = (
  existingSummaries: ContestSummary[],
  incomingSummary: ContestSummary,
): ContestSummary[] => {
  const existingSummary = existingSummaries.find((summary) => summary.id === incomingSummary.id);

  if (!existingSummary) {
    return upsertById(existingSummaries, incomingSummary);
  }

  return upsertById(existingSummaries, {
    ...existingSummary,
    ...incomingSummary,
    team: typeof incomingSummary.team === 'object' ? incomingSummary.team : existingSummary.team,
  });
};

export const applyTasksUpdate = (results: ContestResults, tasks: any[]): ContestResults => {
  const existingTasks = new Map((results.task_set || []).map((task) => [task.id, task]));
  return {
    ...results,
    task_set: tasks
      .map((task) => mergeTaskWithExistingCollections(task, existingTasks.get(task.id)))
      .sort((a, b) => (a.index || 0) - (b.index || 0)),
  };
};

export const applyTestsUpdate = (results: ContestResults, tests: any[]): ContestResults => {
  const testsByTask = new Map<number, any[]>();
  tests.forEach((test) => {
    const taskTests = testsByTask.get(test.task) || [];
    taskTests.push(test);
    testsByTask.set(test.task, taskTests);
  });

  return {
    ...results,
    task_set: (results.task_set || []).map((task) => {
      if (!testsByTask.has(task.id)) {
        return task;
      }

      const existingTests = new Map((task.tasktest_set || []).map((test) => [test.id, test]));
      const nextTests = (testsByTask.get(task.id) || [])
        .map((test) => ({
          ...(existingTests.get(test.id) || {}),
          ...test,
          teamtestscore_set: existingTests.get(test.id)?.teamtestscore_set || [],
        }))
        .sort((a, b) => (a.index || 0) - (b.index || 0));

      return {
        ...task,
        tasktest_set: nextTests,
      };
    }),
  };
};

export const applyTeamsUpdate = (results: ContestResults, teams: ContestTeam[]): ContestResults => ({
  ...results,
  contest_teams: teams,
});

export const applyScoreUpdate = (results: ContestResults, message: ScoreUpdateMessage): ContestResults => {
  const nextResults: ContestResults = {
    ...results,
    contestsummary_set: [...(results.contestsummary_set || [])],
    task_set: (results.task_set || []).map((task) => ({
      ...task,
      tasksummary_set: [...(task.tasksummary_set || [])],
      tasktest_set: (task.tasktest_set || []).map((test) => ({
        ...test,
        teamtestscore_set: [...(test.teamtestscore_set || [])],
      })),
    })),
  };

  if (message.contest_summary) {
    nextResults.contestsummary_set = mergeContestSummaryUpdate(nextResults.contestsummary_set, message.contest_summary);
  }

  if (message.task_summary) {
    nextResults.task_set = nextResults.task_set.map((task) => {
      if (task.id !== message.task_summary?.task) {
        return task;
      }
      return {
        ...task,
        tasksummary_set: upsertById(task.tasksummary_set || [], message.task_summary),
      };
    });
  }

  if (message.test_score) {
    nextResults.task_set = nextResults.task_set.map((task) => ({
      ...task,
      tasktest_set: (task.tasktest_set || []).map((test) => {
        if (test.id !== message.test_score?.task_test) {
          return test;
        }
        return {
          ...test,
          teamtestscore_set: upsertById(test.teamtestscore_set || [], message.test_score),
        };
      }),
    }));
  }

  return nextResults;
};

/**
 * The scoring of the tests of `fresh` (a newly fetched copy of the results) in `results`, everything else of `results`
 * left as it is: a score update says nothing about whether the scores are still provisional or who did not fly, so
 * these are fetched again and merged in, without replacing the table the user is looking at.
 */
export const mergeTestScoring = (results: ContestResults, fresh: ContestResults): ContestResults => {
  const scoringByTest = new Map<number, Test['scoring']>();
  (fresh.task_set || []).forEach((task) => (task.tasktest_set || []).forEach((test) => scoringByTest.set(test.id, test.scoring)));
  return {
    ...results,
    task_set: (results.task_set || []).map((task) => ({
      ...task,
      tasktest_set: (task.tasktest_set || []).map((test) =>
        scoringByTest.has(test.id) ? { ...test, scoring: scoringByTest.get(test.id) } : test,
      ),
    })),
  };
};

/**
 * The standings points and overall results of `fresh` in `results`: a score changes the places of the other teams, which
 * a score update does not say.
 */
export const mergeStandingsPoints = (results: ContestResults, fresh: ContestResults): ContestResults => ({
  ...results,
  overall_result_method: fresh.overall_result_method,
  standings_points: fresh.standings_points,
  contestsummary_set: fresh.standings_points ? fresh.contestsummary_set || results.contestsummary_set : results.contestsummary_set,
});

/** Whether the test of the results is linked to a task of the quality model, whose scores depend on the other flights. */
export const isQualityTest = (results: ContestResults, testId: number | undefined): boolean =>
  testId !== undefined &&
  (results.task_set || []).some((task) =>
    (task.tasktest_set || []).some((test) => test.id === testId && test.scoring?.scoring_model === 'quality'),
  );

const SCORING_REFRESH_DELAY_MS = 4000;
let scoringRefreshTimer: ReturnType<typeof setTimeout> | undefined;

const cancelScoringRefresh = () => {
  clearTimeout(scoringRefreshTimer);
  scoringRefreshTimer = undefined;
};

let permissionsRequest = 0;

/**
 * Whether the page showing `contestId` may offer edit controls: the viewer may change the contest, and both the
 * permission and the results shown belong to that contest.
 */
export const canEditContest = (
  state: Pick<ContestResultsState, 'canChangeContest' | 'permissionContestId' | 'resultsContestId'>,
  contestId: number | null | undefined,
): boolean =>
  contestId != null &&
  state.canChangeContest &&
  state.permissionContestId === contestId &&
  state.resultsContestId === contestId;

export const useContestResultsStore = create<ContestResultsState>((set, get) => ({
  contestId: null,
  results: null,
  loading: false,
  error: null,
  wsConnected: true,
  canChangeContest: false,
  resultsContestId: null,
  permissionContestId: null,

  setContestId: (id) => set({ contestId: id }),
  setResults: (results) => set({ results }),
  setLoading: (loading) => set({ loading }),
  setError: (error) => set({ error }),
  setWsConnected: (wsConnected) => set({ wsConnected }),

  applyRealtimeMessage: (message, contestId) => {
    if (!message || typeof message !== 'object') {
      return;
    }
    // A message from the socket of the contest shown before (it may still deliver one after the page moved on)
    const shownContestId = get().contestId;
    if (contestId != null && shownContestId !== null && contestId !== shownContestId) {
      return;
    }

    if (message.type === 'contest.results' && message.results) {
      const resultsContestId = message.results.id ?? contestId ?? shownContestId;
      if (shownContestId !== null && resultsContestId !== shownContestId) {
        return;
      }
      set({ results: message.results, resultsContestId: resultsContestId ?? null });
      return;
    }

    const currentResults = get().results;
    if (!currentResults) {
      return;
    }
    // The results still shown are those of the contest shown before, until this one's have loaded
    if (shownContestId !== null && get().resultsContestId !== shownContestId) {
      return;
    }

    if (message.type === 'contest.tasks' && Array.isArray(message.tasks)) {
      set({ results: applyTasksUpdate(currentResults, message.tasks) });
      return;
    }

    if (message.type === 'contest.tests' && Array.isArray(message.tests)) {
      set({ results: applyTestsUpdate(currentResults, message.tests) });
      return;
    }

    if (message.type === 'contest.teams' && Array.isArray(message.teams)) {
      set({ results: applyTeamsUpdate(currentResults, message.teams) });
      return;
    }

    if (message.type === 'score.update') {
      const update = message as ScoreUpdateMessage;
      set({ results: applyScoreUpdate(currentResults, update) });
      if (
        currentResults.overall_result_method === 'standings_points' ||
        isQualityTest(currentResults, update.task_test_id ?? update.test_score?.task_test)
      ) {
        get().scheduleScoringRefresh();
      }
    }
  },

  scheduleScoringRefresh: () => {
    // A flight of a quality task changes the scores of the others, and with the last one the scores stop being
    // provisional: ask again once the updates of a moment have come in
    clearTimeout(scoringRefreshTimer);
    scoringRefreshTimer = setTimeout(async () => {
      const current = get().results;
      if (!current?.id) return;
      try {
        const response = await fetch(reverse('contests-results-details', current.id));
        if (!response.ok) return;
        const fresh = await response.json();
        const latest = get().results;
        // Another contest may have been loaded while this one was fetched: its scores are not these
        if (latest && latest.id === current.id) {
          const merged = mergeTestScoring(latest, fresh);
          set({ results: latest.overall_result_method === 'standings_points' ? mergeStandingsPoints(merged, fresh) : merged });
        }
      } catch {
        // The table is still right about the scores; only the provisional note may be a moment old
      }
    }, SCORING_REFRESH_DELAY_MS);
  },

  fetchResults: async (id: number) => {
    // A refresh scheduled for the contest that was shown must not land on the one that is loading
    cancelScoringRefresh();
    set({ contestId: id, loading: true, error: null });
    try {
      const response = await fetch(reverse('contests-results-details', id));
      if (!response.ok) {
        throw new Error('Failed to fetch contest results');
      }
      const data = await response.json();
      // Another contest was opened while this one loaded: its answer is the one to show
      if (get().contestId !== id) return;
      set({ results: data, resultsContestId: id, loading: false });
    } catch (error: any) {
      if (get().contestId !== id) return;
      console.error('Error fetching results:', error);
      set({ error: error.message, loading: false });
    }
  },

  fetchPermissions: async (id: number) => {
    // Until the answer comes, and if it fails, the page shows no edit controls; the server checks every change anyway
    const request = ++permissionsRequest;
    set({ contestId: id, canChangeContest: false, permissionContestId: null });
    try {
      const response = await fetch(reverse('contests-my-permissions', id), { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) return;
      const data = await response.json();
      // Another contest may have been opened while this one was asked about
      if (request === permissionsRequest && get().contestId === id) {
        set({ canChangeContest: data.change_contest === true, permissionContestId: id });
      }
    } catch {
      // No edit controls
    }
  },

  createOrUpdateTask: async (contestId: number, task: Task) => {
    const url = task.id ? reverse('tasks-detail', contestId, task.id) : reverse('tasks-list', contestId);
    const method = task.id ? 'PUT' : 'POST';
    const payload: Partial<Task> = { ...task };
    if (method === 'POST') {
      delete payload.id;
    }
    payload.contest = contestId;

    try {
      const response = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken')!,
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        throw new Error(await getErrorMessage(response));
      }
    } catch (error: any) {
      console.error('Error creating/updating task:', error);
      set({ error: error.message });
    }
  },

  createOrUpdateTest: async (contestId: number, taskId: number, test: Test) => {
    const url = test.id ? reverse('tasktests-detail', contestId, test.id) : reverse('tasktests-list', contestId);
    const method = test.id ? 'PUT' : 'POST';
    const payload: Partial<Test> = { ...test };
    if (method === 'POST') {
      delete payload.id;
    }
    payload.task = taskId;

    try {
      const response = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken')!,
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        throw new Error(await getErrorMessage(response));
      }
    } catch (error: any) {
      console.error('Error creating/updating test:', error);
      set({ error: error.message });
    }
  },

  deleteTask: async (contestId: number, taskId: number) => {
    const url = reverse('tasks-detail', contestId, taskId);
    try {
      const response = await fetch(url, {
        method: 'DELETE',
        headers: {
          'X-CSRFToken': getCookie('csrftoken')!,
        },
      });

      if (!response.ok) {
        throw new Error(await getErrorMessage(response));
      }
    } catch (error: any) {
      console.error('Error deleting task:', error);
      set({ error: error.message });
    }
  },

  deleteTest: async (contestId: number, testId: number) => {
    const url = reverse('tasktests-detail', contestId, testId);
    try {
      const response = await fetch(url, {
        method: 'DELETE',
        headers: {
          'X-CSRFToken': getCookie('csrftoken')!,
        },
      });

      if (!response.ok) {
        throw new Error(await getErrorMessage(response));
      }
    } catch (error: any) {
      console.error('Error deleting test:', error);
      set({ error: error.message });
    }
  },

  deleteTeamResults: async (contestId: number, teamId: number) => {
    // Was previously DELETE-ing contestteams-detail with the *team* id, but that viewset's
    // pk is the ContestTeam row's own id (a separate model/id space from Team), so this always
    // 404ed. contests-team-results-delete (ContestViewSet.team_results_delete, viewsets.py)
    // is the correct endpoint - it removes both the ContestTeam signup and the team's
    // ContestSummary row, and broadcasts the update over the results websocket.
    const url = reverse('contests-team-results-delete', contestId);
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken')!,
        },
        body: JSON.stringify({ team_id: teamId }),
      });

      if (!response.ok) {
        throw new Error('Failed to delete team results');
      }
    } catch (error: any) {
      console.error('Error deleting team results:', error);
      set({ error: error.message });
    }
  },
}));
