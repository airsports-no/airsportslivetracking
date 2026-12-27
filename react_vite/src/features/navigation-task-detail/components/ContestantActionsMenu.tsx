import React, { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { EllipsisVertical } from 'lucide-react';
import { reverse, generatePath } from '../../../urls';
import { deleteContestant, recalculateTrack, resetCalculator } from '../api';
import { ContestantRow, supportsDeclarationEditing } from '../types';
import FlightSummaryModal, { FlightSummaryModalHandle } from '../../../components/common/FlightSummaryModal';
import GateTimesModal, { GateTimesModalHandle } from './GateTimesModal';
import PlayingCardsModal, { PlayingCardsModalHandle } from './PlayingCardsModal';
import RecalculateStartTimeModal from './RecalculateStartTimeModal';
import UploadGpxModal from './UploadGpxModal';

interface ContestantActionsMenuProps {
  contestant: ContestantRow;
  contestId: number;
  navigationTaskId: number;
  taskSubtype?: string | null;
  isPokerRun?: boolean;
  canManage: boolean;
  timeZone: string;
  /** The task's minutes from take-off to the starting point, for the start time "Recalculate with new start time" opens with. */
  minutesToStartingPoint: number;
  onRefresh: () => void;
  /** Renders the trigger as a vertical-ellipsis icon button (mobile) instead of the text "Actions" button (desktop). */
  iconTrigger?: boolean;
}

// GPX download and "processing statistics" still link out to the classic Django pages - see
// project memory for what's still pending. Editing a contestant is triggered by clicking its
// team name in ContestantList, not from this menu.
const ContestantActionsMenu: React.FC<ContestantActionsMenuProps> = ({
  contestant,
  contestId,
  navigationTaskId,
  taskSubtype,
  isPokerRun,
  canManage,
  timeZone,
  minutesToStartingPoint,
  onRefresh,
  iconTrigger,
}) => {
  const [recalculating, setRecalculating] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const startTimeModalRef = useRef<HTMLDialogElement>(null);
  const gpxModalRef = useRef<HTMLDialogElement>(null);
  const gateTimesModalRef = useRef<GateTimesModalHandle>(null);
  const playingCardsModalRef = useRef<PlayingCardsModalHandle>(null);
  const flightSummaryModalRef = useRef<FlightSummaryModalHandle>(null);

  const handleRecalculateTrack = async () => {
    if (recalculating || !window.confirm(
        'Score this flight again from its track loaded again from the tracker? An uploaded track, or a flight the tracker has no positions for, is scored again from its stored positions.'
      )) return;
    setRecalculating(true);
    try {
      await recalculateTrack(contestId, navigationTaskId, contestant.pk);
      onRefresh();
    } catch (err: any) {
      window.alert(err.message || 'Failed to recalculate the live track');
    } finally {
      setRecalculating(false);
    }
  };

  const handleResetCalculator = async () => {
    if (
      resetting ||
      !window.confirm('Reset? This clears the track/score and does not restart tracking - use Restart Calculator for that.')
    )
      return;
    setResetting(true);
    try {
      await resetCalculator(contestId, navigationTaskId, contestant.pk);
      onRefresh();
    } catch (err: any) {
      window.alert(err.message || 'Failed to reset the calculator');
    } finally {
      setResetting(false);
    }
  };

  const handleDelete = async () => {
    if (deleting || !window.confirm(`Delete contestant #${contestant.contestant_number}? This cannot be undone.`)) return;
    setDeleting(true);
    try {
      await deleteContestant(contestId, navigationTaskId, contestant.pk);
      onRefresh();
    } catch (err: any) {
      window.alert(err.message || 'Failed to delete contestant');
      setDeleting(false);
    }
  };

  return (
    <div className="dropdown dropdown-end dropdown-left">
      <label tabIndex={0} className={iconTrigger ? 'btn btn-square btn-ghost btn-sm' : 'btn btn-ghost btn-xs px-1'}>
        {iconTrigger ? <EllipsisVertical size={20} /> : 'Actions'}
      </label>
      <ul tabIndex={0} className="dropdown-content menu p-2 shadow bg-base-100 rounded-box w-52 z-50">
        <li>
          <button type="button" onClick={() => gateTimesModalRef.current?.open()} className="w-full text-left">
            View / remove penalties
          </button>
        </li>
        <li>
          <a href={reverse('contestant_map', contestant.pk)}>Map</a>
        </li>
        {document.configuration.is_superuser && (
          <li>
            <button type="button" onClick={() => flightSummaryModalRef.current?.open()} className="w-full text-left">
              AI flight summary
            </button>
          </li>
        )}
        {supportsDeclarationEditing(taskSubtype) && (
          <li>
            <Link
              to={generatePath('CONTESTANT_DECLARATION', {
                contestId: String(contestId),
                navigationTaskId: String(navigationTaskId),
                contestantId: String(contestant.pk),
              })}
            >
              Edit declaration
            </Link>
          </li>
        )}
        {canManage && (
          <>
            <li>
              <hr className="my-1 border-base-200" />
            </li>
            <li>
              <a href={`${reverse('navigationtask_flightordersprogress', navigationTaskId)}?contestant_pk=${contestant.pk}`}>
                Generate flight order
              </a>
            </li>
            <li>
              <button type="button" onClick={() => gpxModalRef.current?.showModal()} className="w-full text-left">
                Upload GPX
              </button>
            </li>
            <li>
              <a href={reverse('contestant_downloadgpxtrack', contestant.pk)}>Download GPX</a>
            </li>
            <li>
              <button type="button" disabled={recalculating} onClick={handleRecalculateTrack} className="w-full text-left">
                Recalculate live track
              </button>
            </li>
            <li>
              <button type="button" onClick={() => startTimeModalRef.current?.showModal()} className="w-full text-left">
                Recalculate with new start time
              </button>
            </li>
            <li>
              <button type="button" disabled={resetting} onClick={handleResetCalculator} className="w-full text-left">
                Reset Calculator
              </button>
            </li>
            <li>
              <a href={reverse('processingstatistics', contestant.pk)}>Processing statistics</a>
            </li>
            {isPokerRun && (
              <li>
                <button type="button" onClick={() => playingCardsModalRef.current?.open()} className="w-full text-left">
                  Playing cards
                </button>
              </li>
            )}
            <li>
              <hr className="my-1 border-base-200" />
            </li>
            <li>
              <button type="button" disabled={deleting} onClick={handleDelete} className="w-full text-left text-error">
                Delete
              </button>
            </li>
          </>
        )}
      </ul>
      <GateTimesModal
        ref={gateTimesModalRef}
        contestId={contestId}
        navigationTaskId={navigationTaskId}
        contestantId={contestant.pk}
        contestantNumber={contestant.contestant_number}
        canManage={canManage}
        timeZone={timeZone}
        onChanged={onRefresh}
      />
      {document.configuration.is_superuser && (
        <FlightSummaryModal ref={flightSummaryModalRef} contestantId={contestant.pk} />
      )}
      {canManage && (
        <>
          <UploadGpxModal
            ref={gpxModalRef}
            contestId={contestId}
            navigationTaskId={navigationTaskId}
            contestantId={contestant.pk}
            onUploaded={onRefresh}
          />
          <RecalculateStartTimeModal
            ref={startTimeModalRef}
            contestId={contestId}
            navigationTaskId={navigationTaskId}
            contestantId={contestant.pk}
            takeoffTime={contestant.takeoff_time}
            minutesToStartingPoint={minutesToStartingPoint}
            onRecalculated={onRefresh}
          />
          {isPokerRun && (
            <PlayingCardsModal
              ref={playingCardsModalRef}
              contestId={contestId}
              navigationTaskId={navigationTaskId}
              contestant={contestant}
              canManage={canManage}
              onChanged={onRefresh}
            />
          )}
        </>
      )}
    </div>
  );
};

export default ContestantActionsMenu;
