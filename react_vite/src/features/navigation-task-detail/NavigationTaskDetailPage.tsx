import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Calendar, Check, ClipboardList, MapPin, Plus, Trophy } from 'lucide-react';
import { Loading } from '../route-editor/components/basicComponents';
import { fetchNavigationTask } from '../competition-map/api';
import { fetchRunningCalculators, shareNavigationTask, NavigationTaskVisibility } from './api';
import { NavigationTaskDetail } from './types';
import ContestantList from './components/ContestantList';
import QuickAddContestantModal, { QuickAddContestantModalHandle } from './components/QuickAddContestantModal';
import TaskManagementMenu from './components/TaskManagementMenu';
import ScoringExplanationCard from '../../components/common/ScoringExplanationCard';
import { generatePath } from '../../urls';
import { formatDateInterval } from '../../utils';
import { calculatorStatusChanged, createLatestGuard } from './utils';

const visibilityOf = (task: NavigationTaskDetail): NavigationTaskVisibility => {
  return task.is_public ? 'public' : 'private';
};

const VISIBILITY_OPTIONS: { value: NavigationTaskVisibility; label: string; description: string }[] = [
  { value: 'private', label: 'Private', description: 'Only people you have given access can see this task.' },
  { value: 'public', label: 'Public', description: 'Everybody can see it, which also makes the contest public. Needed for pilots to find it and book their own start time without having access to the contest.' },
];

const NavigationTaskDetailPage: React.FC = () => {
  const { contestId, navigationTaskId } = useParams<{ contestId: string; navigationTaskId: string }>();
  const [task, setTask] = useState<NavigationTaskDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sharingBusy, setSharingBusy] = useState(false);
  const [runningStatus, setRunningStatus] = useState<Record<number, boolean>>({});
  const quickAddModalRef = useRef<QuickAddContestantModalHandle>(null);

  // Only the response of the request started last is used: an older one that arrives late must not overwrite a newer one
  const latestLoad = useRef(createLatestGuard());

  // [silent] reloads the data behind the page that is already shown, without replacing it with the loading indicator.
  // Resolves to whether the task was loaded (false when it failed, or a later request has replaced this one).
  const load = useCallback(async (silent?: unknown): Promise<boolean> => {
    if (!contestId || !navigationTaskId) return true;
    const isLatest = latestLoad.current.start();
    try {
      if (silent !== true) setLoading(true);
      const data = await fetchNavigationTask(Number(contestId), Number(navigationTaskId), { organiserView: true });
      if (!isLatest()) return false;
      setTask(data as unknown as NavigationTaskDetail);
      setError(null);
      return true;
    } catch (err: any) {
      if (isLatest()) setError(err.message || 'Failed to load navigation task');
      return false;
    } finally {
      if (isLatest()) setLoading(false);
    }
  }, [contestId, navigationTaskId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!navigationTaskId) return;
    let cancelled = false;
    // The contestants' state and score are loaded with the page. A calculator that starts or stops (a flight begins or
    // ends, an uploaded or generated track has been scored) changes them, so the list is then loaded again.
    let previous: Record<number, boolean> | null = null;
    // A change that has not been loaded yet (the reload failed): it is tried again at every poll until it succeeds
    let reloadPending = false;
    const poll = async () => {
      try {
        const statuses = await fetchRunningCalculators(Number(navigationTaskId));
        if (!cancelled) {
          const next: Record<number, boolean> = Object.fromEntries(statuses);
          setRunningStatus(next);
          if (previous && calculatorStatusChanged(previous, next)) reloadPending = true;
          previous = next;
          if (reloadPending) {
            reloadPending = false;
            load(true).then((loaded) => {
              if (!loaded && !cancelled) reloadPending = true;
            });
          }
        }
      } catch {
        // Transient polling failures aren't worth surfacing as a page-level error.
      }
    };
    poll();
    const interval = setInterval(poll, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [navigationTaskId, load]);

  const handleShare = async (visibility: NavigationTaskVisibility) => {
    if (!contestId || !navigationTaskId) return;
    setSharingBusy(true);
    try {
      await shareNavigationTask(Number(contestId), Number(navigationTaskId), visibility);
      await load();
    } catch (err: any) {
      setError(err.message || 'Failed to update sharing');
    } finally {
      setSharingBusy(false);
    }
  };

  if (loading && !task) return <Loading />;
  if (error && !task) return <div className="alert alert-error m-4">{error}</div>;
  if (!task) return null;

  const canManage = task.user_has_change_permission;
  const visibility = visibilityOf(task);

  return (
    <div className="container mx-auto p-4">
      {error && <div className="alert alert-error mb-4">{error}</div>}

      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <div className="flex items-center gap-4">
          <Link
            to={generatePath('MISSION_DASHBOARD_DETAIL', { contestId: contestId! })}
            className="btn btn-sm btn-outline gap-2"
          >
            <ArrowLeft size={16} />
            Back to contest
          </Link>
          <h1 className="text-2xl font-bold">{task.name}</h1>
        </div>
        <a
          href={task.tracking_link}
          target="_blank"
          rel="noopener noreferrer"
          className="btn btn-sm btn-outline btn-info gap-1"
        >
          <MapPin size={14} />
          Live Map
        </a>
      </div>
      {task.task_subtype_definition && (
        <p className="text-xs uppercase tracking-wide text-gray-400 font-semibold">
          {task.task_subtype_definition.coarse_family_label}
          <span className="mx-1 opacity-50">·</span>
          {task.task_subtype_definition.display_name}
        </p>
      )}
      <p className="text-sm text-gray-500 mb-4">{formatDateInterval(task.start_time, task.finish_time)}</p>

      <div className="flex flex-wrap items-center justify-between gap-3 mb-6 bg-base-200/50 border border-base-300 rounded-box p-2">
        <div className="flex flex-wrap items-center gap-3">
          {/* Navigation: destinations that just show data about this task. */}
          <div className="join">
            <Link
              to={generatePath('SCORECARD_EDITOR', { contestId: contestId!, navigationTaskId: navigationTaskId! })}
              className="btn btn-sm btn-ghost join-item gap-1"
            >
              <ClipboardList size={14} />
              Scorecard
            </Link>
            <Link
              to={generatePath('CONTEST_RESULTS_TABLE', { contestId: contestId! })}
              className="btn btn-sm btn-ghost join-item gap-1"
            >
              <Trophy size={14} />
              Results
            </Link>
            {canManage && (
              <Link
                to={generatePath('CONTESTANT_SCHEDULING', { contestId: contestId!, navigationTaskId: navigationTaskId! })}
                className="btn btn-sm btn-ghost join-item gap-1"
              >
                <Calendar size={14} />
                Scheduling
              </Link>
            )}
          </div>
        </div>

        {canManage && (
          <div className="flex items-center gap-2">
            {/* Actions: the primary "do something" affordance stays a prominent button; anything
                less frequent lives behind the management dropdown instead of crowding the bar. */}
            <button type="button" className="btn btn-sm btn-primary gap-1" onClick={() => quickAddModalRef.current?.open()}>
              <Plus size={14} />
              Quick Add
            </button>
            <TaskManagementMenu contestId={Number(contestId)} navigationTaskId={Number(navigationTaskId)} task={task} onRefresh={load} />
          </div>
        )}
      </div>

      {canManage && (
        <div className="mb-6 flex items-center gap-3">
          <span className="font-semibold text-sm">Visibility:</span>
          <div className="join">
            {VISIBILITY_OPTIONS.map((option) => {
              const isActive = visibility === option.value;
              return (
                <button
                  key={option.value}
                  disabled={sharingBusy}
                  onClick={() => handleShare(option.value)}
                  title={option.description}
                  className={`btn btn-sm join-item gap-1 ${isActive ? 'btn-primary' : 'btn-ghost'}`}
                >
                  {isActive && <Check size={14} />}
                  {option.label}
                </button>
              );
            })}
          </div>
          <span className="text-xs opacity-70">
            {VISIBILITY_OPTIONS.find((option) => option.value === visibility)?.description}
          </span>
        </div>
      )}

      {canManage && task.guest_capacity_status.show_guest_capacity_warning && (
        <div
          className={`alert ${task.guest_capacity_status.guest_capacity_full ? 'alert-warning' : 'alert-info'} shadow-sm mb-6 text-sm`}
        >
          <div>
            <div className="font-bold">Pilot capacity status</div>
            {task.guest_capacity_status.guest_capacity_full ? (
              <div>
                {task.guest_capacity_status.guest_created_contestants} / {task.guest_capacity_status.guest_capacity_limit} guest
                pilot slots are now reserved on this task. The contest owner is exempt. To enable more slots, remove an
                unstarted contestant that is holding a reservation, reuse an already-counted pilot, or apply a larger token
                or club pass.
              </div>
            ) : (
              <div>
                {task.guest_capacity_status.guest_created_contestants} / {task.guest_capacity_status.guest_capacity_limit} guest
                pilot slots are reserved on this task. The contest owner is exempt.
              </div>
            )}
          </div>
        </div>
      )}

      <div className="divider" />

      <h2 className="text-xl font-bold mb-4">Contestants ({task.contestant_set.length})</h2>
      <ContestantList
        contestants={task.contestant_set}
        contestId={Number(contestId)}
        navigationTaskId={Number(navigationTaskId)}
        taskSubtype={task.task_subtype}
        isPokerRun={task.is_poker_run}
        canManage={canManage}
        timeZone={task.time_zone}
        minutesToStartingPoint={task.minutes_to_starting_point}
        runningStatus={runningStatus}
        onRefresh={load}
      />

      {canManage && (
        <QuickAddContestantModal
          ref={quickAddModalRef}
          contestId={Number(contestId)}
          navigationTaskId={Number(navigationTaskId)}
          onAdded={load}
        />
      )}

      {task.scoring_explanation && (
        <ScoringExplanationCard
          className="mt-8"
          collapsible
          explanation={task.scoring_explanation}
          footer={
            <Link
              to={generatePath('SCORECARD_EDITOR', { contestId: contestId!, navigationTaskId: navigationTaskId! })}
              className="link link-primary inline-flex items-center gap-1"
            >
              <ClipboardList size={14} />
              {canManage ? 'Open the scorecard to change how the task is scored' : 'See the scorecard'}
            </Link>
          }
        />
      )}
    </div>
  );
};

export default NavigationTaskDetailPage;
