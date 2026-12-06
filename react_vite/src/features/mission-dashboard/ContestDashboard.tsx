import React, { useState, useEffect, useMemo, useLayoutEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { getPortalRoot } from '../../utils/portalRoot';
import ModalErrorBoundary from '../../components/common/ModalErrorBoundary';
import { Contest, NavigationTask, ContestResults, MyContestTeam } from './types';
import { Contestant } from '../competition-map/types';
import { Loading } from '../route-editor/components/basicComponents';
import TaskCard from './components/TaskCard';
import Leaderboard from './components/Leaderboard';
import { OngoingNavigation } from './types';
import ContestRegistrationForm from './components/ContestRegistrationForm';
import ScheduleFlightForm from './components/ScheduleFlightForm';
import { afterBookedInDialog } from '../pilot-declaration/bookingFlow';
import { needsDeclarationStep } from '../pilot-declaration/declarationForm';
import TaskScoreDisplay from './components/TaskScoreDisplay';
import UpcomingFlights from './components/UpcomingFlights';
import PublicityIcon from './components/PublicityIcon';
import { HelpCircle } from 'lucide-react'; // Import HelpCircle
import { reverse, generatePath } from '../../urls';
import { useMissionDashboardStore } from './store';
import { canDeleteContest, canManageContest, hasCapacityHeadroomForCurrentUsage } from './permissions';
import { fetchNavigationTask } from '../competition-map/api';
import { formatDateInterval } from '../../utils';
import NavigationTaskCreationFlow from '../contest-management/components/NavigationTaskCreationFlow';
import TeamRegistrationFlow from '../contest-management/components/TeamRegistrationFlow';
import ImportTeamsPanel from '../contest-management/components/ImportTeamsPanel';
import ImportTeamsFromFilePanel from '../contest-management/components/ImportTeamsFromFilePanel';
import TeamList from '../contest-management/components/TeamList';
import ContestSettingsForm from '../contest-management/components/ContestSettingsForm';
import ContestTokenPanel from './components/ContestTokenPanel';
import AnnouncementPanel from './components/AnnouncementPanel';
import ContestSetupChecklist from './components/ContestSetupChecklist';
import { accessSourceLabel } from './accessLabels';
import ConceptHint from '../../components/common/ConceptHint';
import ContestPermissionsPanel from '../contest-management/components/ContestPermissionsPanel';
import ContestSquadronsPanel from '../contest-management/components/ContestSquadronsPanel';
import ContestSeriesPanel from '../contest-management/components/ContestSeriesPanel';
import BusyOverlay from '../../components/common/BusyOverlay';
import * as contestManagementApi from '../contest-management/api';
import {
    assignContestToken,
    replaceContestToken,
    deleteContest,
    fetchContestPermissions,
    addContestPermission,
    changeContestPermission,
    removeContestPermission,
    ContestPermissionGrant,
} from './api';
import { ContestTeamListItem } from '../contest-management/types';

const ContestDashboard = () => {
    const { contestId } = useParams<{ contestId: string }>();
    const navigate = useNavigate();
    const {
        contestsById,
        myFutureFlights,
        myPreviousFlights,
        myContestTeams,
        ongoingNavigations,
        results,
        fetchContest,
        fetchMyFutureFlights,
        fetchMyPreviousFlights,
        fetchContestResults,
        refreshContestAfterSettingsSaved,
        fetchMyContestTeams,
        fetchOngoingNavigation,
        withdraw,
        cancelFlight,
    } = useMissionDashboardStore();

    const contest = contestsById[Number(contestId)];
    const contestResults = results[Number(contestId)];

    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    // Errors from actions (withdraw, cancel, loading scores) must not replace the whole page
    const [actionError, setActionError] = useState<string | null>(null);

    const [toastMessage, setToastMessage] = useState<string[] | null>(null);

    useEffect(() => {
        if (toastMessage) {
            const timer = setTimeout(() => setToastMessage(null), 5000);
            return () => clearTimeout(timer);
        }
    }, [toastMessage]);

    const [showRegistrationForm, setShowRegistrationForm] = useState(false);
    const [showScheduleForm, setShowScheduleForm] = useState<NavigationTask | null>(null);
    const closeScheduleForm = async (warnings?: string[]) => {
        if (warnings && warnings.length > 0) {
            setToastMessage(warnings);
        }
        setShowScheduleForm(null);
        await fetchMyContestTeams(true);
        await fetchMyFutureFlights(true);
        await fetchContest(contest!.id, true);
    };

    // The same step after booking as the booking page (bookingFlow.ts): a task with a declaration goes on to the
    // declaration, which ends the booking itself (the app is signalled there, the website returns to this dashboard).
    // Without one, the app gets its signal at once and the website stays here as it always did.
    const finishScheduling = (warnings: string[] | undefined, booked: Contestant | undefined, navigationTaskId: number) => {
        const ids = {
            contestId: contest!.id,
            navigationTaskId,
            returnTo: generatePath('MISSION_DASHBOARD_DETAIL', { contestId: contest!.id }),
        };
        const refreshLists = () => Promise.all([fetchMyContestTeams(true), fetchMyFutureFlights(true), fetchContest(ids.contestId, true)]);
        afterBookedInDialog(booked, ids, navigate, () => void closeScheduleForm(warnings));
        // On the way to the declaration the lists are refreshed in the background, so that they are right when the pilot returns
        if (needsDeclarationStep(booked?.declaration_status?.need)) {
            setShowScheduleForm(null);
            void refreshLists().catch(() => undefined);
        }
    };

    const [viewingScoresForTask, setViewingScoresForTask] = useState<NavigationTask | null>(null);
    const [loadingTaskScores, setLoadingTaskScores] = useState(false);

    // Owner-only management tools (task creation, team management) - rendered inline below
    // instead of on a separate page, so there's a single contest view for every visitor.
    const [showCreateTask, setShowCreateTask] = useState(false);
    const [teams, setTeams] = useState<ContestTeamListItem[]>([]);
    const [teamsLoading, setTeamsLoading] = useState(true);
    const [teamsError, setTeamsError] = useState<string | null>(null);
    const [editingContestTeam, setEditingContestTeam] = useState<ContestTeamListItem | 'new' | null>(null);
    const [showImportTeams, setShowImportTeams] = useState(false);
    const [showImportTeamsFile, setShowImportTeamsFile] = useState(false);
    const [showSettingsModal, setShowSettingsModal] = useState(false);
    const [showPermissionsModal, setShowPermissionsModal] = useState(false);
    const [permissionGrants, setPermissionGrants] = useState<ContestPermissionGrant[]>([]);
    const [permissionsLoading, setPermissionsLoading] = useState(false);
    const [permissionsError, setPermissionsError] = useState<string | null>(null);
    const [deleting, setDeleting] = useState(false);
    // The deletion goes on at the server even if the page is left meanwhile: then nobody is sent home after it.
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);
    const [deleteError, setDeleteError] = useState<string | null>(null);
    const latestTeamsContestId = useRef(contestId);

    const canManageThisContest = canManageContest(contest);
    const hasTokenCapacityHeadroom = hasCapacityHeadroomForCurrentUsage(contest?.access_status);

    const refreshTeams = async () => {
        if (!contestId) return;
        const requestedContestId = contestId;
        setTeamsLoading(true);
        setTeamsError(null);
        try {
            const result = await contestManagementApi.fetchContestTeams(Number(requestedContestId));
            if (requestedContestId === latestTeamsContestId.current) setTeams(result);
        } catch (err) {
            if (requestedContestId === latestTeamsContestId.current) setTeamsError((err as Error).message);
        } finally {
            if (requestedContestId === latestTeamsContestId.current) setTeamsLoading(false);
        }
    };

    const refreshPermissions = () => {
        if (!contestId) return;
        const requestedContestId = contestId;
        // Clear the previous contest's rows immediately - otherwise they stay rendered (and
        // actionable) under the new contest's heading until this fetch resolves.
        setPermissionGrants([]);
        setPermissionsLoading(true);
        setPermissionsError(null);
        fetchContestPermissions(Number(requestedContestId))
            .then(result => {
                if (requestedContestId === latestTeamsContestId.current) setPermissionGrants(result);
            })
            .catch(err => {
                if (requestedContestId === latestTeamsContestId.current) setPermissionsError((err as Error).message);
            })
            .finally(() => {
                if (requestedContestId === latestTeamsContestId.current) setPermissionsLoading(false);
            });
    };

    useEffect(() => {
        latestTeamsContestId.current = contestId;
        // Reset unconditionally, even when the new contest isn't manageable by this user -
        // otherwise navigating from a manageable contest to one this user can't manage would
        // leave the previous contest's permission rows (and an already-open permissions modal)
        // showing against the new, wrong contest.
        // eslint-disable-next-line react-hooks/set-state-in-effect
        setPermissionGrants([]);
        setShowPermissionsModal(false);
        if (canManageThisContest) {
            refreshTeams();
            refreshPermissions();
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [contestId, canManageThisContest]);

    const handleDeleteContest = async () => {
        if (!window.confirm(`Delete contest "${contest.name}"? This cannot be undone.`)) return;
        setDeleting(true);
        setDeleteError(null);
        try {
            await deleteContest(contest.id);
            if (mounted.current) navigate('/');
        } catch (err) {
            if (!mounted.current) return;
            setDeleteError((err as Error).message);
            setDeleting(false);
        }
    };


    const hasFutureFlightsScheduled = useMemo(() => {
        if (!contest || !myFutureFlights) return false;
        const now = new Date();
        return contest.navigationtask_set.some(task => {
            const isTaskScheduledForMe = myFutureFlights.some(flight => flight.navigation_task === task.pk);
            return isTaskScheduledForMe && new Date(task.finish_time) > now;
        });
    }, [contest, myFutureFlights]);

    const myContestantIds = useMemo(() => {
        const allMyContestantIds = [
            ...myFutureFlights.map(f => f.id),
            ...myPreviousFlights.map(f => f.id)
        ];
        return new Set(allMyContestantIds);
    }, [myFutureFlights, myPreviousFlights]); // Updated dependency array

    const refreshData = () => {
        if (contestId) {
            setLoading(true);
            const promises = [
                fetchContest(Number(contestId)),
                fetchContestResults(Number(contestId)),
                fetchOngoingNavigation(true),
            ];
            if (document.configuration.isAuthenticated) {
                promises.push(fetchMyFutureFlights());
                promises.push(fetchMyPreviousFlights());
                promises.push(fetchMyContestTeams());
            }

            Promise.all(promises).catch(err => {
                setError((err as Error).message)
            })
            .finally(() => setLoading(false));
        }
    }

    useLayoutEffect(() => {
        document.querySelector('main')?.scrollTo(0, 0);
    }, [contestId, loading]);

    useEffect(() => {
        refreshData();
        
        const interval = setInterval(() => {
            if (contestId) {
                // Swallow errors here (unlike refreshData's Promise.all above, which surfaces
                // them via setError): a background poll tick failing - e.g. a transient mobile
                // network blip (Sentry JAVASCRIPT-REACT-2/3/4, all WebKit's generic "Load
                // failed" fetch-abort error) - shouldn't show an error banner over data that's
                // already on screen, and the next tick two minutes later will just retry.
                // Without a .catch() here these were uncaught promise rejections.
                Promise.all([
                    fetchContest(Number(contestId), true),
                    fetchContestResults(Number(contestId), true),
                    fetchOngoingNavigation(true),
                ]).catch(() => {});
            }
        }, 2 * 60 * 1000); // Refresh every 2 minutes

        return () => clearInterval(interval);
    }, [contestId]);
    
    const handleWithdrawClick = async (contestId: number) => {
        if (!window.confirm('Withdraw your team from this contest?')) return;
        setActionError(null);
        try {
            await withdraw(contestId);
            await fetchContest(contestId, true);
        } catch (error) {
            setActionError((error as Error).message);
        }
    };

    const handleCancelFlight = async (contestId: number, navigationTaskId: number, futureContantId: number) => {
        setActionError(null);
        try {
            await cancelFlight(contestId, navigationTaskId, futureContantId);
        } catch (error) {
            setActionError((error as Error).message);
        }
    };

    const handleViewScoresClick = async (task: NavigationTask) => {
        setActionError(null);
        setLoadingTaskScores(true);
        setViewingScoresForTask(task); // Show modal immediately with partial data
        try {
            const fullTaskData = await fetchNavigationTask(contest.id, task.pk);
            setViewingScoresForTask(fullTaskData);
        } catch (err) {
            setActionError('Failed to load task scores.');
            setViewingScoresForTask(null);
        } finally {
            setLoadingTaskScores(false);
        }
    };

    const getTaskStatus = (task: NavigationTask): 'Open' | 'Scheduled' | 'Live' | 'Finalized' => {
        if (ongoingNavigations.some(nav => nav.pk === task.pk)) {
            return 'Live';
        }
        if (new Date(task.finish_time) < new Date()) {
            return 'Finalized';
        }

        const isTaskScheduled = myFutureFlights.some(flight => flight.navigation_task === task.pk);
        if (isTaskScheduled) {
            return 'Scheduled';
        }
        
        return 'Open';
    };

    if (loading) return <div className="w-screen h-screen flex items-center justify-center"><Loading /></div>;
    if (error) return <div className="alert alert-error">{error}</div>;
    if (!contest) return <div className="alert alert-warning">Contest not found.</div>;

    const userContestTeam = myContestTeams.find(team => team.contest === contest?.id);
    const canSchedule = document.configuration.isAuthenticated && (!userContestTeam || !!userContestTeam?.is_user_pilot);
    const isRegisteredButNotPilot = !!userContestTeam && !userContestTeam.is_user_pilot;

    const tasksForThisContest = new Set(contest.navigationtask_set.map(t => t.pk));
    const upcomingFlightsForThisContest = myFutureFlights.filter(f => tasksForThisContest.has(f.navigation_task));

    return (
        <div className="container mx-auto p-4" data-theme="aviation">
            {deleting && (
                <BusyOverlay message={`Deleting “${contest.name}”…`} detail="This can take a while for a contest with many tasks and contestants." />
            )}
            {actionError && (
                <div role="alert" className="alert alert-error mb-4">
                    <span className="flex-1">{actionError}</span>
                    <button className="btn btn-ghost btn-xs" onClick={() => setActionError(null)}>Dismiss</button>
                </div>
            )}
            {/* Below the navigation bar (z-[5000], about 32px high), which would otherwise cover the warning. */}
            {toastMessage && (
                <div className="toast toast-top toast-end z-[2000]" style={{ top: '3rem' }}>
                    {toastMessage.map((msg, idx) => (
                         <div key={idx} className="alert alert-warning">
                            <span>{msg}</span>
                        </div>
                    ))}
                </div>
            )}
            {/* Modals for forms */}
            {showCreateTask && createPortal(
                <ModalErrorBoundary onReset={() => setShowCreateTask(false)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <NavigationTaskCreationFlow
                            entry={{ kind: 'contest', contestId: contest.id }}
                            initialContest={contest}
                            onCancel={() => setShowCreateTask(false)}
                            onCreated={createdContestId => {
                                setShowCreateTask(false);
                                fetchContest(createdContestId, true);
                            }}
                        />
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {editingContestTeam && createPortal(
                <ModalErrorBoundary onReset={() => setEditingContestTeam(null)}>
                <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                    <TeamRegistrationFlow
                        contestId={contest.id}
                        editingContestTeam={editingContestTeam === 'new' ? undefined : editingContestTeam}
                        onCancel={() => setEditingContestTeam(null)}
                        onSaved={async savedTeam => {
                            // A full reload, not an optimistic local merge: an edit doesn't just
                            // replace the edited row's own ContestTeam (new id, old one deleted -
                            // see Contest.replace_team) - if the edited pilot/aeroplane/club
                            // combination now matches a DIFFERENT team that already has its own
                            // separate registration in this contest, replace_team deletes *that*
                            // row too, merging the two. Reconstructing the resulting list locally
                            // would have to duplicate that matching logic; refetching from the
                            // server is simpler and always correct. Awaited (not fire-and-forget)
                            // so the modal doesn't close, letting Edit be reopened, until the list
                            // it reads from is actually fresh.
                            await refreshTeams();
                            setEditingContestTeam(null);
                            // Non-blocking: the team is registered, only the tracking set-up is pending. Shown once the
                            // dialog is closed and the list is fresh, so it is neither hidden behind the dialog nor
                            // expired (5 s) while the list was reloading.
                            if (savedTeam.tracking_notice) setToastMessage([savedTeam.tracking_notice]);
                            // The organizer may have just registered themselves (as pilot or
                            // copilot) via this admin flow - without this, the visitor-facing
                            // Register team button (driven by myContestTeams) would keep showing
                            // as available until a full page reload.
                            await fetchMyContestTeams(true);
                        }}
                    />
                </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showImportTeams && createPortal(
                <ModalErrorBoundary onReset={() => setShowImportTeams(false)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <ImportTeamsPanel
                            contestId={contest.id}
                            onCancel={() => setShowImportTeams(false)}
                            onImported={() => {
                                // The panel stays open to show the result; it closes itself via onCancel.
                                refreshTeams();
                            }}
                        />
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showImportTeamsFile && createPortal(
                <ModalErrorBoundary onReset={() => setShowImportTeamsFile(false)}>
                    <ImportTeamsFromFilePanel
                        contestId={contest.id}
                        onClose={() => setShowImportTeamsFile(false)}
                        onImported={summary => {
                            setToastMessage([summary]);
                            refreshTeams();
                            // The organiser may have imported themselves: refresh their own registrations too. A
                            // failure here does not make the import a failure.
                            Promise.resolve(fetchMyContestTeams(true)).catch(() => undefined);
                        }}
                    />
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showSettingsModal && createPortal(
                <ModalErrorBoundary onReset={() => setShowSettingsModal(false)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <div className="card bg-base-100 shadow-xl max-w-2xl w-full mx-auto">
                            <div className="card-body">
                                <div className="flex items-center justify-between">
                                    <h2 className="card-title">Contest settings</h2>
                                    <button type="button" className="btn btn-sm btn-circle btn-ghost" onClick={() => setShowSettingsModal(false)}>
                                        ✕
                                    </button>
                                </div>
                                <ContestSettingsForm
                                    contest={contest}
                                    onSaved={() => {
                                        refreshContestAfterSettingsSaved(contest.id).catch(() => {});
                                        setShowSettingsModal(false);
                                    }}
                                />
                            </div>
                        </div>
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showPermissionsModal && canManageThisContest && createPortal(
                <ModalErrorBoundary onReset={() => setShowPermissionsModal(false)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <div className="card bg-base-100 shadow-xl max-w-2xl w-full mx-auto">
                            <div className="card-body">
                                <div className="flex items-center justify-between">
                                    <h2 className="card-title">Permissions</h2>
                                    <button type="button" className="btn btn-sm btn-circle btn-ghost" onClick={() => setShowPermissionsModal(false)}>
                                        ✕
                                    </button>
                                </div>
                                {permissionsError && <div className="alert alert-error mb-2">{permissionsError}</div>}
                                <ContestPermissionsPanel
                                    grants={permissionGrants}
                                    currentUserId={document.configuration.userId ?? -1}
                                    loading={permissionsLoading}
                                    onAdd={async (identifier, level) => {
                                        await addContestPermission(contest.id, identifier, level);
                                        refreshPermissions();
                                    }}
                                    onChange={async (userId, level) => {
                                        await changeContestPermission(contest.id, userId, level);
                                        refreshPermissions();
                                    }}
                                    onRemove={async userId => {
                                        await removeContestPermission(contest.id, userId);
                                        refreshPermissions();
                                    }}
                                />
                                <ContestSquadronsPanel contestId={contest.id} />
                                <ContestSeriesPanel contestId={contest.id} />
                            </div>
                        </div>
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showRegistrationForm && createPortal(
                <ModalErrorBoundary onReset={() => setShowRegistrationForm(false)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <ContestRegistrationForm
                            contest={contest}
                            myContestTeams={myContestTeams}
                            onClose={async () => {
                                setShowRegistrationForm(false);
                                await fetchMyContestTeams(true);
                                await fetchContest(contest.id, true);
                            }}
                        />
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {showScheduleForm && createPortal(
                <ModalErrorBoundary onReset={() => setShowScheduleForm(null)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <ScheduleFlightForm
                            contest={contest}
                            navigationTaskId={showScheduleForm.pk}
                            myContestTeams={myContestTeams}
                            onClose={closeScheduleForm}
                            onRegistered={(warnings?: string[], booked?: Contestant) =>
                                finishScheduling(warnings, booked, showScheduleForm.pk)
                            }
                        />
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}
            {viewingScoresForTask && createPortal(
                <ModalErrorBoundary onReset={() => setViewingScoresForTask(null)}>
                    <div className="fixed inset-0 bg-black/50 z-[9999] flex justify-center items-start overflow-y-auto p-4">
                        <div className="card bg-base-100 shadow-xl max-w-4xl w-full">
                            <div className="card-body">
                                {loadingTaskScores ? (
                                    <Loading />
                                ) : (
                                    <TaskScoreDisplay task={viewingScoresForTask} myContestantIds={myContestantIds} contestId={contest.id} />
                                )}
                                <div className="card-actions justify-end">
                                    <button onClick={() => setViewingScoresForTask(null)} className="btn">Close</button>
                                </div>
                            </div>
                        </div>
                    </div>
                </ModalErrorBoundary>,
                getPortalRoot()
            )}

            {/* Contest Header */}
            <div className="mb-8">
                {(contest.header_image || contest.logo) && (
                    <img
                        src={contest.header_image || contest.logo}
                        alt={contest.name}
                        className="w-full h-64 object-cover rounded-lg mb-4"
                    />
                )}
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div className="flex flex-col md:flex-row md:items-center">
                        {contest.logo && (
                            <img src={contest.logo} alt={`${contest.name} logo`} className="hidden md:block h-24 w-24 mr-4" />
                        )}
                        <div>
                            <h1 className="text-4xl font-bold flex items-center gap-2">
                                {contest.name}
                                <PublicityIcon isPublic={contest.is_public} size={24} />
                            </h1>
                            <p className="text-lg text-gray-400">{formatDateInterval(contest.start_time, contest.finish_time)}</p>
                            <p className="flex items-center gap-2">
                                {contest.latitude?.toFixed(2)}, {contest.longitude?.toFixed(2)}
                                {contest.country_flag_url && (
                                    <img src={contest.country_flag_url} alt={`${contest.country} flag`} className="w-6 h-4 inline-block" />
                                )}
                            </p>
                            {contest.time_zone && <p className="text-sm text-gray-500">Time Zone: {contest.time_zone}</p>}
                            {contest.contest_website && (
                                <a href={contest.contest_website} target="_blank" rel="noopener noreferrer" className="link link-primary">
                                    Contest Website
                                </a>
                            )}
                        </div>
                    </div>
                     <div className="flex flex-wrap items-center justify-end gap-2 w-full md:w-auto">
                        {canManageThisContest && (
                            <>
                                <button className="btn btn-accent btn-sm" onClick={() => setShowCreateTask(true)}>
                                    Add navigation task
                                </button>
                                <button className="btn btn-accent btn-outline btn-sm" onClick={() => setShowSettingsModal(true)}>
                                    Contest settings
                                </button>
                                <button className="btn btn-accent btn-outline btn-sm" onClick={() => setShowPermissionsModal(true)}>
                                    Permissions{permissionGrants.length > 0 ? ` (${permissionGrants.length})` : ''}
                                </button>
                            </>
                        )}
                        {(() => {
                            if (userContestTeam?.is_user_pilot) {
                                return (
                                    <div className="flex gap-2">
                                    <button className="btn btn-outline" onClick={() => setShowRegistrationForm(true)}>Edit team</button>
                                    <div className="tooltip tooltip-bottom" data-tip={hasFutureFlightsScheduled ? "Cannot withdraw, you have scheduled flights in the future. Cancel them first." : ""}>
                                        <button
                                            className="btn btn-warning"
                                            onClick={() => handleWithdrawClick(contest.id)}
                                            disabled={hasFutureFlightsScheduled}
                                        >
                                            Withdraw
                                        </button>
                                    </div>
                                    </div>
                                );
                            } else if (userContestTeam) {
                                return (
                                    <button className="btn btn-info" disabled>Registered</button>
                                );
                            } else if (document.configuration.isAuthenticated) {
                                return (
                                    <button className="btn btn-primary" onClick={() => setShowRegistrationForm(true)}>Register my team</button>
                                );
                            } else {
                                return (
                                    <div className="text-sm text-gray-500 p-2 border border-gray-300 rounded-md">
                                        {(() => {
                                            const next = encodeURIComponent(window.location.pathname + window.location.search);
                                            return (<>
                                                Please <a href={`${reverse('login')}?next=${next}`} className="link link-primary">log in</a> or <a href={`/accounts/signup/?next=${next}`} className="link link-primary">create an account</a> to participate in the contest.
                                            </>);
                                        })()}
                                    </div>
                                );
                            }
                        })()}
                    </div>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
                {/* Tasks */}
                <div className="lg:col-span-2 order-1 lg:order-2">
                    {upcomingFlightsForThisContest.length > 0 && (
                        <div className="mb-8">
                            <h2 className="text-2xl font-bold mb-4">My Upcoming Flights</h2>
                            <UpcomingFlights myFutureFlights={upcomingFlightsForThisContest} contests={contest ? [contest] : []} onCancel={handleCancelFlight} />
                        </div>
                    )}
                    <div className="flex flex-wrap justify-between items-center mb-4 gap-2">
                        <h2 className="text-2xl font-bold flex items-center gap-2">
                            Tasks
                            <div className="dropdown dropdown-hover dropdown-left">
                                <label tabIndex={0} className="m-1"><HelpCircle size={20} className="cursor-pointer" /></label>
                                <div tabIndex={0} className="dropdown-content z-[1] menu p-2 shadow bg-base-200 rounded-box w-64">
                                    <p className="font-bold">Open:</p>
                                    <p className="mb-2">The task's finish time has not passed, and you currently do not have a flight scheduled for it. You can book a start time for it.</p>
                                    <p className="font-bold">Scheduled:</p>
                                    <p className="mb-2">You have booked a start time.</p>
                                    <p className="font-bold">Live:</p>
                                    <p className="mb-2">The task is actively being tracked.</p>
                                    <p className="font-bold">Finalized:</p>
                                    <p>The task's finish time has passed and results are available.</p>
                                </div>
                            </div>
                        </h2>
                        <p className="text-sm text-gray-500">Times in {contest.time_zone}</p>
                    </div>
                    {canManageThisContest && (
                        <ConceptHint id="contest-structure" title="How a contest is organised" className="mb-4">
                            This contest holds <strong>navigation tasks</strong> (the flights, each built from a route) and <strong>teams</strong> (pilot, optional co-pilot and aircraft).
                            A team flying a task becomes a <strong>contestant</strong>, one flight with a start time and a score.
                        </ConceptHint>
                    )}
                    {canManageThisContest && (
                        <ContestSetupChecklist
                            key={contest.id}
                            contest={contest}
                            teamCount={teamsLoading ? contest.contest_team_count : teams.length}
                            onAddTask={() => setShowCreateTask(true)}
                            onAddTeam={() => setEditingContestTeam('new')}
                            onOpenSettings={() => setShowSettingsModal(true)}
                        />
                    )}
                    {canManageThisContest && (
                        <div className="mb-8">
                            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                                {!hasTokenCapacityHeadroom && (
                                    <ContestTokenPanel
                                        grants={contest.available_token_grants}
                                        currentTokenGrantId={contest.access_status?.token_grant_id}
                                        onAssign={async tokenGrantId => {
                                            await assignContestToken(contest.id, tokenGrantId);
                                            fetchContest(contest.id, true);
                                        }}
                                        onReplace={async tokenGrantId => {
                                            await replaceContestToken(contest.id, tokenGrantId);
                                            fetchContest(contest.id, true);
                                        }}
                                    />
                                )}
                            </div>

                            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mt-6">
                                {contest.current_token_assignment && !contest.current_token_assignment.is_active_now && (
                                    <div className="alert alert-warning shadow-sm lg:col-span-2">
                                        <div>
                                            <div className="font-bold">Archive Mode</div>
                                            <div className="text-sm">
                                                This contest token ({contest.current_token_assignment.token_type_name}) expired on{' '}
                                                {contest.current_token_assignment.expires_at &&
                                                    new Date(contest.current_token_assignment.expires_at).toLocaleString()}
                                                . Historical results remain readable, but creating new tasks or launching new
                                                live sessions requires a new token or annual pass.
                                            </div>
                                        </div>
                                    </div>
                                )}

                                {!!contest.club_access_grants?.length && (
                                    <div className="card bg-base-200 shadow-sm border border-base-300">
                                        <div className="card-body p-5">
                                            <h3 className="card-title text-lg">Club access</h3>
                                            <div className="space-y-2">
                                                {contest.club_access_grants.map((grant, index) => (
                                                    <div key={index} className="rounded-lg bg-base-100 p-3 text-sm">
                                                        <div className="font-semibold">{grant.tier_label}</div>
                                                        <div className="opacity-70">
                                                            Competing pilots: {grant.contestant_limit == null ? 'Unlimited' : grant.contestant_limit}
                                                        </div>
                                                    </div>
                                                ))}
                                            </div>
                                        </div>
                                    </div>
                                )}

                                {!!contest.club_manager_memberships?.length && (
                                    <div className="card bg-base-200 shadow-sm border border-base-300">
                                        <div className="card-body p-5">
                                            <h3 className="card-title text-lg">Club managers</h3>
                                            <div className="space-y-2">
                                                {contest.club_manager_memberships.map(membership => (
                                                    <div key={membership.email} className="rounded-lg bg-base-100 p-3 text-sm flex justify-between gap-2">
                                                        <span>{membership.email}</span>
                                                        <span className="badge badge-ghost badge-sm">{membership.role}</span>
                                                    </div>
                                                ))}
                                            </div>
                                        </div>
                                    </div>
                                )}
                            </div>
                        </div>
                    )}
                    {canManageThisContest && contest.navigationtask_set.length === 0 && (
                        <div className="card bg-base-100 shadow mb-4">
                            <div className="card-body items-center text-center">
                                <p className="font-semibold">No navigation tasks yet</p>
                                <p className="text-sm opacity-70">A navigation task is one flight event in this contest, built from a route and a scoring ruleset.</p>
                                <button className="btn btn-primary btn-sm" onClick={() => setShowCreateTask(true)}>Add your first navigation task</button>
                            </div>
                        </div>
                    )}
                    <div className="space-y-4">
                        {/* The server only sends the tasks this user may see (private ones only to the contest's audience) */}
                        {contest.navigationtask_set
                            .map(task => {
                                return (
                                    <TaskCard
                                        key={task.pk}
                                        name={task.name}
                                        status={getTaskStatus(task)}
                                        contestId={contest.id}
                                        taskId={task.pk}
                                        start_time={task.start_time}
                                        finish_time={task.finish_time}
                                        tracking_link={task.tracking_link}
                                        onScheduleClick={() => setShowScheduleForm(task)}
                                        onViewScoresClick={() => handleViewScoresClick(task)}
                                        canSchedule={canSchedule}
                                        allow_self_management={task.allow_self_management}
                                        isRegisteredButNotPilot={isRegisteredButNotPilot}
                                        is_public={task.is_public}
                                        timeZone={contest.time_zone}
                                        route={task.route}
                                        flown_contestants_count={task.flown_contestants_count}
                                        canManage={canManageThisContest}
                                        contestIsPublic={contest.is_public}
                                        taskSubtypeDefinition={task.task_subtype_definition}
                                    />
                                );
                            })}
                    </div>
                </div>

                {/* Leaderboard */}
                <div className="order-2 lg:order-1">
                    <div className="flex justify-between items-center">
                        <h2 className="text-2xl font-bold mb-4">Leaderboard</h2>
                        <Link to={generatePath('CONTEST_RESULTS_TABLE', { contestId: contestId })} className="btn btn-primary">View Full Results</Link>
                    </div>
                    <Leaderboard results={contestResults || null} />

                    {canManageThisContest && (
                        <div className="card bg-base-100 shadow mt-8">
                            <div className="card-body">
                                <div className="flex flex-col gap-2">
                                    <h3 className="card-title">Registered teams</h3>
                                    <div className="flex flex-wrap gap-2">
                                        <button className="btn btn-accent btn-outline btn-sm" onClick={() => setShowImportTeams(true)}>
                                            Copy from a contest
                                        </button>
                                        <button className="btn btn-accent btn-outline btn-sm" onClick={() => setShowImportTeamsFile(true)}>
                                            Import from a file
                                        </button>
                                        <button className="btn btn-accent btn-sm" onClick={() => setEditingContestTeam('new')}>
                                            Add team
                                        </button>
                                    </div>
                                </div>
                                {teamsLoading ? (
                                    <Loading />
                                ) : teamsError ? (
                                    <div className="alert alert-error">
                                        <span>Failed to load teams: {teamsError}</span>
                                        <button type="button" className="btn btn-sm" onClick={refreshTeams}>
                                            Retry
                                        </button>
                                    </div>
                                ) : (
                                    <TeamList
                                        contestId={contest.id}
                                        teams={teams}
                                        onEdit={contestTeam => setEditingContestTeam(contestTeam)}
                                        onRemoved={contestTeamId => setTeams(prev => prev.filter(item => item.id !== contestTeamId))}
                                        canRemove={canDeleteContest(contest)}
                                        onRemoveFailed={message => setToastMessage([message])}
                                    />
                                )}
                            </div>
                        </div>
                    )}

                    {/* Contest managers only: the server also refuses anybody without change permission on the contest. */}
                    {canManageThisContest && (
                        <div className="mt-8">
                            <AnnouncementPanel key={contest.id} contestId={contest.id} tasks={contest.navigationtask_set} />
                        </div>
                    )}
                </div>
            </div>

            {canManageThisContest && (
                <div className="mt-8 space-y-6">
                    <div className="card bg-base-200 shadow-sm border border-base-300">
                        <div className="card-body p-5">
                            <h3 className="card-title text-lg">Access &amp; limits</h3>
                            <div className="flex items-center gap-2 mb-2 flex-wrap">
                                <span className="badge badge-info">{contest.access_status?.tier_label}</span>
                                <span className="text-xs opacity-70">{accessSourceLabel(contest.access_status?.source_type)}</span>
                            </div>
                            <div className="bg-base-100 rounded-lg p-3 text-sm">
                                {contest.access_status?.contestants_used != null && (
                                    <>
                                        <div className="opacity-70">Competing pilots</div>
                                        <div className="font-semibold">
                                            {contest.access_status.contestants_used} /{' '}
                                            {contest.access_status.contestant_limit == null ? 'Unlimited' : contest.access_status.contestant_limit}
                                        </div>
                                        <p className="text-xs opacity-70 mt-2">
                                            Counts include pilots that have already started, even if you later remove them.
                                        </p>
                                    </>
                                )}
                            </div>
                        </div>
                    </div>

                    <div className="card bg-error/10 border border-error/30 shadow-sm">
                        <div className="card-body p-5">
                            <h3 className="card-title text-lg text-error">Danger zone</h3>
                            <p className="text-sm opacity-80">
                                Deleting a contest permanently removes it, its navigation tasks, and all results.
                            </p>
                            {deleteError && <div className="alert alert-error text-sm py-2">{deleteError}</div>}
                            <div className="card-actions justify-end">
                                <button className="btn btn-error btn-sm" disabled={deleting} onClick={handleDeleteContest}>
                                    {deleting && <span className="loading loading-spinner"></span>}
                                    Delete contest
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            )}

            <Link to="/" className="btn btn-secondary mt-4">Back to Dashboard</Link>
        </div>
    );
};
export default ContestDashboard;
