import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Settings } from 'lucide-react';
import { generatePath, reverse } from '../../../urls';
import { deleteNavigationTask, generateTaskImages, refreshEditableRoute, removeAllContestants, waitForGeneratedPdf } from '../api';
import { useToast } from '../../competition-map/hooks/useToast';
import { useMissionDashboardStore } from '../../mission-dashboard/store';
import { NavigationTaskDetail } from '../types';
import { routeReloadErrorMessage } from '../routeReloadMessage';
import BusyOverlay from '../../../components/common/BusyOverlay';
import BatchUpdateContestantsModal from './BatchUpdateContestantsModal';
import ContestantFormModal, { ContestantFormModalHandle } from './ContestantFormModal';
import DuplicateTaskModal, { DuplicateTaskModalHandle } from './DuplicateTaskModal';
import FlightOrderConfigurationModal, { FlightOrderConfigurationModalHandle } from './FlightOrderConfigurationModal';
import GenerateNavigationMapModal, { GenerateNavigationMapModalHandle } from './GenerateNavigationMapModal';
import GenerateSpeedMapsModal, { GenerateSpeedMapsModalHandle } from './GenerateSpeedMapsModal';
import TestFlightsModal, { TestFlightsModalHandle } from './TestFlightsModal';
import UpdateTaskDetailsModal from './UpdateTaskDetailsModal';

interface TaskManagementMenuProps {
  contestId: number;
  navigationTaskId: number;
  task: NavigationTaskDetail;
  onRefresh: () => void;
}

const TaskManagementMenu: React.FC<TaskManagementMenuProps> = ({ contestId, navigationTaskId, task, onRefresh }) => {
  const navigate = useNavigate();
  const { showToast, ToastContainer, toasts, removeToast } = useToast();
  const [removingContestants, setRemovingContestants] = useState(false);
  const [reloadingRoute, setReloadingRoute] = useState(false);
  const [makingImages, setMakingImages] = useState(false);
  const [deleting, setDeleting] = useState(false);
  // The deletion goes on at the server even if the page is left meanwhile: then nobody is sent to the dashboard after.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const updateDetailsModalRef = useRef<HTMLDialogElement>(null);
  const flightOrderConfigModalRef = useRef<FlightOrderConfigurationModalHandle>(null);
  const generateMapModalRef = useRef<GenerateNavigationMapModalHandle>(null);
  const speedMapsModalRef = useRef<GenerateSpeedMapsModalHandle>(null);
  const testFlightsModalRef = useRef<TestFlightsModalHandle>(null);
  const addContestantModalRef = useRef<ContestantFormModalHandle>(null);
  const batchUpdateModalRef = useRef<HTMLDialogElement>(null);
  const duplicateModalRef = useRef<DuplicateTaskModalHandle>(null);

  const nextContestantNumber =
    task.contestant_set.length > 0 ? Math.max(...task.contestant_set.map((c) => c.contestant_number)) + 1 : 1;

  const handleRemoveContestants = async () => {
    if (removingContestants || !window.confirm('Remove all contestants from this navigation task?')) return;
    setRemovingContestants(true);
    try {
      await removeAllContestants(contestId, navigationTaskId);
      onRefresh();
    } catch (err: any) {
      showToast(err.message || 'Failed to remove contestants', 'error');
    } finally {
      setRemovingContestants(false);
    }
  };

  const handleReloadRoute = async () => {
    if (reloadingRoute || !window.confirm('Reload the route from the linked editable route?')) return;
    setReloadingRoute(true);
    try {
      const result = await refreshEditableRoute(contestId, navigationTaskId);
      onRefresh();
      if (result.reloaded) {
        showToast(`Route reloaded: ${result.number_of_waypoints} waypoints, ${result.route_length_nm} NM.`, 'success', 8000);
      } else {
        showToast('The editable route has no track to load, so the route is as it was.', 'warning');
      }
    } catch (err: any) {
      showToast(routeReloadErrorMessage(err), 'error');
    } finally {
      setReloadingRoute(false);
    }
  };

  // The turning point images and observation photos as one PDF, made in the background and downloaded when it is ready
  const handleTaskImages = async () => {
    if (makingImages) return;
    setMakingImages(true);
    try {
      const { status_check_url } = await generateTaskImages(contestId, navigationTaskId);
      const result = await waitForGeneratedPdf(status_check_url, () => !mounted.current);
      if (result?.url) {
        window.location.href = result.url;
        showToast('The images are ready and are being downloaded.', 'success', 8000);
      }
    } catch (err: any) {
      showToast(err.message || 'Failed to make the images', 'error');
    } finally {
      if (mounted.current) setMakingImages(false);
    }
  };

  const handleDelete = async () => {
    if (deleting || !window.confirm(`Delete navigation task "${task.name}"? This cannot be undone.`)) return;
    setDeleting(true);
    try {
      await deleteNavigationTask(contestId, navigationTaskId);
      // The mission dashboard caches contest data (including its navigation task list) and
      // only refetches on mount when nothing is cached yet - without a forced refresh here,
      // landing back on it after this navigate() would still show the just-deleted task until
      // a manual page reload evicted the stale cache entry.
      await useMissionDashboardStore.getState().fetchContest(contestId, true);
      if (mounted.current) navigate(generatePath('MISSION_DASHBOARD_DETAIL', { contestId: String(contestId) }));
    } catch (err: any) {
      if (!mounted.current) return;
      showToast(err.message || 'Failed to delete navigation task', 'error');
      setDeleting(false);
    }
  };

  return (
    <div className="dropdown dropdown-end">
      <label tabIndex={0} className="btn btn-sm btn-ghost gap-1" title="Management">
        <Settings size={16} />
        Manage
      </label>
      <ul tabIndex={0} className="dropdown-content z-[1] menu p-2 shadow bg-base-100 rounded-box w-72">
        <li className="menu-title">
          <span>Contestants</span>
        </li>
        <li>
          {/* Advanced path for power users - Quick Add, scheduling, and contestant self-registration
              cover the common cases; this exposes the full field set (tracker id, adaptive start,
              wind/air-speed overrides, etc). */}
          <button type="button" onClick={() => addContestantModalRef.current?.open()} className="w-full text-left">
            Add contestant (advanced)
          </button>
        </li>
        <li>
          <button type="button" onClick={() => batchUpdateModalRef.current?.showModal()} className="w-full text-left">
            Batch update contestants
          </button>
        </li>
        <li>
          <button type="button" disabled={removingContestants} onClick={handleRemoveContestants} className="text-error w-full text-left">
            Clear contestants
          </button>
        </li>
        <li>
          <button type="button" onClick={() => testFlightsModalRef.current?.open()} className="w-full text-left">
            Test flights…
          </button>
        </li>
        {task.editable_route && (
          <>
            <li className="menu-title">
              <span>Route</span>
            </li>
            <li>
              <Link to={generatePath('ROUTE_EDITOR_EDIT', { routeId: String(task.editable_route) })}>Edit route</Link>
            </li>
            <li>
              <button type="button" disabled={reloadingRoute} onClick={handleReloadRoute} className="w-full text-left">
                Reload route
              </button>
            </li>
          </>
        )}
        <li className="menu-title">
          <span>Flight orders &amp; documents</span>
        </li>
        <li>
          <Link to={generatePath('MISSION_DASHBOARD_PHOTOS', { contestId: String(contestId), navigationTaskId: String(navigationTaskId) })}>
            Manage photos
          </Link>
        </li>
        <li>
          <a href={reverse('navigationtask_flightordersprogress', navigationTaskId)}>Generate flight orders</a>
        </li>
        <li>
          <button type="button" onClick={() => flightOrderConfigModalRef.current?.open()} className="w-full text-left">
            Flight order configuration
          </button>
        </li>
        <li>
          <button type="button" onClick={() => generateMapModalRef.current?.open()} className="w-full text-left">
            Navigation map
          </button>
        </li>
        <li>
          <button type="button" onClick={() => speedMapsModalRef.current?.open()} className="w-full text-left">
            Maps for several speeds…
          </button>
        </li>
        <li>
          <button type="button" disabled={makingImages} onClick={handleTaskImages} className="w-full text-left">
            Turning point, unknown leg and photo images (PDF)
          </button>
        </li>
        <li>
          <a href={reverse('navigationtask_qr', navigationTaskId)}>QR Code</a>
        </li>
        {task.allow_self_management && (
          <li>
            <a href={reverse('hangar_flyer', navigationTaskId)}>Hangar flyer</a>
          </li>
        )}
        <li className="menu-title">
          <span>Task</span>
        </li>
        <li>
          <button type="button" onClick={() => updateDetailsModalRef.current?.showModal()} className="w-full text-left">
            Update
          </button>
        </li>
        <li>
          <button type="button" onClick={() => duplicateModalRef.current?.open()} className="w-full text-left">
            Duplicate…
          </button>
        </li>
        <li>
          <button type="button" disabled={deleting} onClick={handleDelete} className="w-full text-left text-error">
            {deleting ? 'Deleting…' : 'Delete'}
          </button>
        </li>
      </ul>
      <UpdateTaskDetailsModal ref={updateDetailsModalRef} contestId={contestId} navigationTaskId={navigationTaskId} task={task} onUpdated={onRefresh} />
      <FlightOrderConfigurationModal ref={flightOrderConfigModalRef} contestId={contestId} navigationTaskId={navigationTaskId} onSaved={() => showToast('Flight order configuration saved.', 'success', 5000)} />
      <ToastContainer toasts={toasts} removeToast={removeToast} />
      {deleting && <BusyOverlay message={`Deleting “${task.name}”…`} />}
      {reloadingRoute && <BusyOverlay message="Reloading the route…" detail="The task's route is rebuilt from the editable route." />}
      {removingContestants && <BusyOverlay message="Removing all contestants…" detail="This can take a while when they have flown a lot." />}
      <TestFlightsModal ref={testFlightsModalRef} contestId={contestId} navigationTaskId={navigationTaskId} onChanged={onRefresh} />
      <GenerateNavigationMapModal ref={generateMapModalRef} contestId={contestId} navigationTaskId={navigationTaskId} />
      <GenerateSpeedMapsModal
        ref={speedMapsModalRef}
        contestId={contestId}
        navigationTaskId={navigationTaskId}
        defaultSpeeds={task.contestant_set.map((contestant) => contestant.air_speed)}
        defaultWindSpeed={task.wind_speed}
        defaultWindDirection={task.wind_direction}
      />
      {makingImages && (
        <BusyOverlay message="Making the image document…" detail="The turning point images are fetched one by one: this takes a minute or two." />
      )}
      <DuplicateTaskModal ref={duplicateModalRef} contestId={contestId} navigationTaskId={navigationTaskId} />
      <ContestantFormModal
        ref={addContestantModalRef}
        contestId={contestId}
        navigationTaskId={navigationTaskId}
        nextContestantNumber={nextContestantNumber}
        taskWindSpeed={task.wind_speed}
        taskWindDirection={task.wind_direction}
        taskMinutesToStartingPoint={task.minutes_to_starting_point}
        onSaved={onRefresh}
      />
      <BatchUpdateContestantsModal
        ref={batchUpdateModalRef}
        contestId={contestId}
        navigationTaskId={navigationTaskId}
        contestants={task.contestant_set}
        onUpdated={onRefresh}
      />
    </div>
  );
};

export default TaskManagementMenu;
