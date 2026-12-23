import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, Download, Printer } from 'lucide-react';
import {
    ApiAccessError,
    FlightRuleSettings,
    ScheduleApiError,
    checkFlightRules,
    deleteContestant,
    fetchContestTeams,
    fetchContestant,
    fetchNavigationTask,
    fetchScheduleCapacityPreview,
    scheduleContestants,
    updateContestant,
} from './api';
import SchedulingForm from './SchedulingForm';
import Timeline, { MoveRecord } from './Timeline';
import ContestantTimetable from './ContestantTimetable';
import { clearFieldErrors, isLandingTask } from './schedulingDefaults';
import ScheduleFeedbackPanel, { ScheduleFeedback } from './ScheduleFeedbackPanel';
import ScheduleConfirmDialog, { PendingRun } from './ScheduleConfirmDialog';
import UndoToast from './UndoToast';
import { checkThenRun, confirmRun } from './scheduleRun';
import { AccessState, FORBIDDEN_TEXT, SIGN_IN_TEXT, accessStateOf, isSignedIn } from './schedulingAccess';
import { buildStartList, buildCsv, csvFileName, startListHeading } from './startList';
import { barLabel, moveWarnings } from './timelineModel';
import { formatInZone, knownZone } from './timeZone';
import { Loading } from '../route-editor/components/basicComponents';
import { useToast } from '../competition-map/hooks/useToast';
import './print.css';
import { generatePath, reverse } from '../../urls';

/** What the server's warnings are as text: they can carry links (HTML), the panel shows plain text. */
const plainText = (html: string): string => html.replace(/<[^>]*>/g, '').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#x27;|&#39;/g, "'");

interface UndoState {
    id: number;
    contestantId: number;
    message: string;
    move: MoveRecord;
}

const readInfoCollapsed = (): boolean => {
    // localStorage can be null (or throw) when DOM storage is disabled - seen in production from a Chrome Mobile WebView
    // (Sentry JAVASCRIPT-REACT-Y). The panel collapses itself after a few visits; without storage it stays open.
    try {
        return parseInt(localStorage.getItem('scheduling_info_visits') ?? '0', 10) >= 3;
    } catch {
        return false;
    }
};

const AccessNotice: React.FC<{ state: Exclude<AccessState, 'ok'>; backTo: string }> = ({ state, backTo }) => {
    let loginUrl = reverse('login');
    if (loginUrl.includes('url-initialization-failed')) loginUrl = '/accounts/login/';
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    return (
        <div className="container mx-auto p-4" data-theme="aviation">
            <div className="max-w-xl mx-auto mt-10 card bg-base-100 shadow-xl" data-testid={`access-${state}`}>
                <div className="card-body">
                    <h1 className="card-title">{state === 'sign-in' ? 'Sign in to schedule' : 'No permission to schedule'}</h1>
                    <p>{state === 'sign-in' ? SIGN_IN_TEXT : FORBIDDEN_TEXT}</p>
                    <div className="card-actions">
                        {state === 'sign-in' && (
                            <a className="btn btn-primary" href={`${loginUrl}?next=${next}`}>
                                Sign in
                            </a>
                        )}
                        <Link to={backTo} className="btn btn-outline">
                            Back to the task
                        </Link>
                    </div>
                </div>
            </div>
        </div>
    );
};

const ContestantScheduling = () => {
    const { contestId, navigationTaskId } = useParams();
    // A new task is a new page: its state starts from nothing
    return <SchedulingPage key={`${contestId}/${navigationTaskId}`} contestId={contestId} navigationTaskId={navigationTaskId} />;
};

const SchedulingPage: React.FC<{ contestId?: string; navigationTaskId?: string }> = ({ contestId, navigationTaskId }) => {
    const [contestTeams, setContestTeams] = useState<any[]>([]);
    const [navigationTask, setNavigationTask] = useState<any>(null);
    const [loading, setLoading] = useState(true);
    const [access, setAccess] = useState<AccessState>('ok');
    const [scheduling, setScheduling] = useState(false);
    const [firstTakeoffTime, setFirstTakeoffTime] = useState<any>(null);
    const [capacityPreview, setCapacityPreview] = useState<any>(null);
    const [capacityQuery, setCapacityQuery] = useState<{ ids: number[]; first?: string } | null>(null);
    const [isInfoCollapsed, setIsInfoCollapsed] = useState(readInfoCollapsed);
    const [feedback, setFeedback] = useState<ScheduleFeedback | null>(null);
    const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
    const [pendingRun, setPendingRun] = useState<PendingRun | null>(null);
    const [undo, setUndo] = useState<UndoState | null>(null);
    const { showToast, ToastContainer, toasts, removeToast } = useToast();
    // The task this page shows now: an answer that was asked for on another task is not put on this one
    const taskKey = `${contestId}:${navigationTaskId}`;
    const currentTaskKey = useRef(taskKey);
    // The page of a task is its own instance (keyed above): once it is gone, an answer that comes late is dropped
    useEffect(() => {
        currentTaskKey.current = taskKey;
        return () => {
            currentTaskKey.current = '';
        };
    }, [taskKey]);

    const taskRef = useRef<any>(null);
    const settingsRef = useRef<FlightRuleSettings>({});
    const undoCounter = useRef(0);
    // The latest move (or Undo, or run) the warnings are for: the answer of a rules check for an older one is dropped
    const moveSequence = useRef(0);

    useEffect(() => {
        taskRef.current = navigationTask;
    }, [navigationTask]);

    // Counts the visits that collapse the information panel after a few
    useEffect(() => {
        try {
            const visits = parseInt(localStorage.getItem('scheduling_info_visits') ?? '0', 10);
            localStorage.setItem('scheduling_info_visits', String(visits + 1));
        } catch {
            // Without storage the panel simply stays as it is
        }
    }, []);

    const applyLoaded = useCallback((teams: any[], task: any) => {
        const state = accessStateOf({ userHasChangePermission: task?.user_has_change_permission }, { authenticated: isSignedIn() });
        setAccess(state);
        setContestTeams(teams);
        setNavigationTask(task);
    }, []);

    const refusal = useCallback(
        (error: any): boolean => {
            if (error instanceof ApiAccessError && [401, 403, 404].includes(error.status)) {
                setAccess(accessStateOf({ refusedWithStatus: error.status }, { authenticated: isSignedIn() }));
                return true;
            }
            showToast(error.message, 'error');
            return false;
        },
        [showToast],
    );

    // The first load: two requests (the contest's teams, with their team in full, and the task), whatever the number of teams
    useEffect(() => {
        if (!contestId || !navigationTaskId) return;
        let active = true;
        Promise.all([fetchContestTeams(Number(contestId)), fetchNavigationTask(Number(contestId), Number(navigationTaskId), true)])
            .then(([teams, task]) => {
                if (active) applyLoaded(teams, task);
            })
            .catch((error) => {
                if (active) refusal(error);
            })
            .finally(() => {
                if (active) setLoading(false);
            });
        return () => {
            active = false;
        };
    }, [contestId, navigationTaskId, applyLoaded, refusal]);

    // Reload after a run, without the spinner
    const reload = useCallback(async () => {
        if (!contestId || !navigationTaskId) return;
        try {
            const [teams, task] = await Promise.all([
                fetchContestTeams(Number(contestId)),
                fetchNavigationTask(Number(contestId), Number(navigationTaskId), true),
            ]);
            applyLoaded(teams, task);
        } catch (error: any) {
            refusal(error);
        }
    }, [contestId, navigationTaskId, applyLoaded, refusal]);

    const handleCapacityChange = useCallback((ids: number[], first?: string) => setCapacityQuery({ ids, first }), []);

    // The capacity of the task for the ticked teams. Until the form has said which are ticked, those that have a flight.
    useEffect(() => {
        if (!contestId || !navigationTaskId || !navigationTask || !firstTakeoffTime) return;
        const ids =
            capacityQuery?.ids ??
            contestTeams
                .filter((ct: any) => navigationTask?.contestant_set?.some((c: any) => c.team?.id === ct.team?.id))
                .map((ct: any) => ct.id);
        const first = capacityQuery?.first ?? (firstTakeoffTime instanceof Date ? firstTakeoffTime.toISOString() : undefined);
        let active = true;
        fetchScheduleCapacityPreview(Number(contestId), Number(navigationTaskId), ids, first)
            .then((preview) => {
                if (active) setCapacityPreview(preview);
            })
            .catch((error) => console.error('Failed to fetch capacity preview', error));
        return () => {
            active = false;
        };
    }, [contestId, navigationTaskId, navigationTask, contestTeams, firstTakeoffTime, capacityQuery]);

    // A run is made in two steps: the server works out what it would do (nothing is written), and a run that deletes or moves
    // flights waits for the organiser to confirm that list. The fingerprint of the checked plan is sent with the real run, which
    // the server refuses when what it would delete is no longer what was shown.
    // The server would not do what was shown (something changed in between): it says what it would do now, and that is what
    // is put in front of the organiser to confirm, instead of an error.
    const showChangedPlan = (error: any, formData: any): boolean => {
        if (!(error instanceof ScheduleApiError) || error.code !== 'plan_changed' || !error.plan) return false;
        // The warnings are those of the new plan, not of the one that was shown
        setPendingRun({ formData, plan: error.plan, notes: [], warnings: error.warnings ?? [] });
        showToast(error.messages[0], 'warning');
        return true;
    };

    const showRefusal = (error: any) => {
        if (error instanceof ScheduleApiError) {
            setFieldErrors(error.fieldErrors);
            const onlyFieldErrors = Object.keys(error.fieldErrors).length > 0;
            if (onlyFieldErrors) {
                showToast('Some of the settings are not valid. Correct the marked fields.', 'error');
            } else {
                setFeedback({ kind: 'error', messages: error.messages });
                showToast(error.messages[0], 'error');
            }
        } else {
            showToast(error.message, 'error');
        }
    };

    const callSchedule = (payload: any) => scheduleContestants(Number(contestId), Number(navigationTaskId), payload);

    const showResult = (result: any) => {
        if (result.status === 'success') {
            showToast('Scheduling successful', 'success');
            setUndo(null);
            reload(); // Reload to get new contestants
        }
        // One panel for everything the run has to say, instead of a toast per warning.
        setFeedback({ kind: 'result', notes: result.notes ?? [], warnings: result.warnings ?? [] });
    };

    const handleSchedule = async (formData: any) => {
        const startedOn = taskKey;
        const stillHere = () => currentTaskKey.current === startedOn;
        moveSequence.current += 1;
        setScheduling(true);
        setFeedback(null);
        setFieldErrors({});
        try {
            if (contestId && navigationTaskId) {
                const checked = await checkThenRun(callSchedule, formData);
                if (!stillHere()) return;
                if (checked.pending) {
                    setPendingRun(checked.pending);
                } else {
                    showResult(checked.result);
                }
            }
        } catch (error: any) {
            if (!stillHere()) return;
            if (!showChangedPlan(error, formData)) showRefusal(error);
        } finally {
            if (stillHere()) setScheduling(false);
        }
    };

    const handleConfirmRun = async () => {
        if (!pendingRun) return;
        const startedOn = taskKey;
        const stillHere = () => currentTaskKey.current === startedOn;
        setScheduling(true);
        try {
            const result = await confirmRun(callSchedule, pendingRun);
            if (!stillHere()) return;
            showResult(result);
            setPendingRun(null);
        } catch (error: any) {
            if (!stillHere()) return;
            if (!showChangedPlan(error, pendingRun.formData)) {
                showRefusal(error);
                setPendingRun(null);
            }
        } finally {
            if (stillHere()) setScheduling(false);
        }
    };

    const replaceContestant = (updated: any) =>
        setNavigationTask((prev: any) => {
            if (!prev) return prev;
            return {
                ...prev,
                contestant_set: prev.contestant_set.map((c: any) => {
                    if (c.id !== updated.id) return c;
                    // Preserve the nested team object if the response only returns an ID
                    const team = typeof updated.team === 'object' && updated.team !== null ? updated.team : c.team;
                    return { ...updated, team };
                }),
            };
        });

    /** After a flight was moved by hand: the one toast with Undo, and a warning for what the move breaks (it is never blocked). */
    const afterMove = async (before: any, updated: any, move: MoveRecord) => {
        const task = taskRef.current;
        const zone = knownZone(task?.time_zone);
        const label = barLabel(before);
        const sequence = ++moveSequence.current;
        undoCounter.current += 1;
        setUndo({
            id: undoCounter.current,
            contestantId: before.id,
            move,
            message: `Moved ${label} from ${formatInZone(move.from.takeoff_time, zone, 'time')} to ${formatInZone(move.to.takeoff_time, zone, 'time')} (${zone}).`,
        });
        const warnings = [
            ...moveWarnings(before, move.to, task, new Date(), zone),
            ...(updated.overlap_warnings ?? []).map((text: string) => plainText(text)),
        ];
        let rulesChecked = !isLandingTask(task);
        if (rulesChecked) {
            try {
                const { conflicts } = await checkFlightRules(Number(contestId), Number(navigationTaskId), settingsRef.current, before.id);
                warnings.push(...conflicts.map((conflict) => conflict.message));
            } catch {
                rulesChecked = false;
                warnings.push("The scheduler's rules (intervals, overtaking, switch times) could not be checked just now.");
            }
        }
        if (sequence !== moveSequence.current) return;
        setFeedback(
            warnings.length > 0
                ? { kind: 'move', title: `${label} was moved - please check`, warnings }
                : null,
        );
    };

    const handleContestantUpdate = async (contestantId: number, updates: any, move?: MoveRecord): Promise<boolean> => {
        const before = taskRef.current?.contestant_set?.find((c: any) => c.id === contestantId);
        try {
            if (contestId && navigationTaskId) {
                const updated = await updateContestant(Number(contestId), Number(navigationTaskId), contestantId, updates);
                replaceContestant(updated);
                if (move && before) afterMove(before, updated, move);
            }
            return true;
        } catch (error: any) {
            showToast(error.message, 'error');
            // Revert to server data for this contestant only
            if (contestId && navigationTaskId) {
                try {
                    replaceContestant(await fetchContestant(Number(contestId), Number(navigationTaskId), contestantId, true));
                } catch (fetchError: any) {
                    console.error('Failed to revert contestant data:', fetchError);
                    reload(); // Fallback to full reload if single fetch fails
                }
            }
            return false;
        }
    };

    // Puts the flight back by saving its old times: the same save as the drag
    const handleUndo = async () => {
        if (!undo) return;
        const { contestantId, move } = undo;
        moveSequence.current += 1;
        setUndo(null);
        setFeedback(null);
        if (await handleContestantUpdate(contestantId, move.from)) {
            showToast('The move was undone', 'success', 4000);
        }
    };

    const handleContestantDelete = async (contestantId: number) => {
        try {
            if (contestId && navigationTaskId) {
                await deleteContestant(Number(contestId), Number(navigationTaskId), contestantId);
                setNavigationTask((prev: any) => {
                    if (!prev) return prev;
                    return {
                        ...prev,
                        contestant_set: prev.contestant_set.filter((c: any) => c.id !== contestantId),
                    };
                });
                setUndo((current) => (current?.contestantId === contestantId ? null : current));
                showToast('Contestant deleted', 'success');
            }
        } catch (error: any) {
            showToast(error.message, 'error');
            reload(); // Reload to restore state if delete failed
        }
    };

    const handleToggleLock = async (contestantId: number, currentLockState: boolean) => {
        await handleContestantUpdate(contestantId, { schedule_locked: !currentLockState });
    };

    const timeZone = knownZone(navigationTask?.time_zone);

    const handleDownloadCsv = () => {
        if (!navigationTask) return;
        const { rows } = buildStartList(navigationTask, timeZone);
        const blob = new Blob([buildCsv(rows)], { type: 'text/csv;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = csvFileName(startListHeading(navigationTask, timeZone, rows));
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    };

    if (loading) return <Loading />;

    const backToTask = generatePath('NAVIGATION_TASK_DETAIL', { contestId: contestId!, navigationTaskId: navigationTaskId! });
    if (access !== 'ok') return <AccessNotice state={access} backTo={backToTask} />;

    const landing = isLandingTask(navigationTask);
    const formatTime = (date: string) => formatInZone(date, timeZone, 'datetime') || '-';
    const hasFlights = Boolean(navigationTask?.contestant_set?.length);

    return (
        <div className="container mx-auto p-4" data-theme="aviation">
            <ToastContainer toasts={toasts} removeToast={removeToast} />
            {undo && (
                <UndoToast
                    id={undo.id}
                    message={undo.message}
                    onUndo={handleUndo}
                    onDismiss={() => setUndo(null)}
                />
            )}
            <ScheduleConfirmDialog
                pending={pendingRun}
                timeZone={timeZone}
                busy={scheduling}
                onConfirm={handleConfirmRun}
                onCancel={() => setPendingRun(null)}
            />
            <div id="scheduling-header" className="flex flex-wrap justify-between items-start gap-3 mb-4">
                <div className="flex flex-wrap items-center gap-3 min-w-0">
                    <Link to={backToTask} className="btn btn-sm btn-outline gap-2">
                        <ArrowLeft size={16} />
                        Back to navigation task
                    </Link>
                    <div className="min-w-0">
                        <h1 className="text-2xl sm:text-3xl font-bold break-words">Schedule Contestants: {navigationTask?.name}</h1>
                        <p className="text-sm opacity-70">
                            Window: {formatTime(navigationTask?.start_time)} - {formatTime(navigationTask?.finish_time)} ({timeZone})
                        </p>
                    </div>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={handleDownloadCsv} className="btn btn-outline btn-sm gap-1" disabled={!hasFlights}>
                        <Download size={16} />
                        Download CSV
                    </button>
                    <button onClick={() => window.print()} className="btn btn-primary btn-sm gap-1" disabled={!hasFlights}>
                        <Printer size={16} />
                        Print start list
                    </button>
                </div>
            </div>

            <div id="scheduling-info" className="alert alert-info shadow-sm mb-6 text-sm">
                <div className="w-full">
                    <div className="flex items-start gap-2">
                        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" className="stroke-current flex-shrink-0 w-6 h-6"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                        <div className="w-full">
                            <div className="flex justify-between items-center cursor-pointer" onClick={() => setIsInfoCollapsed(!isInfoCollapsed)}>
                                <h3 className="font-bold">Scheduling flights</h3>
                                <button className="btn btn-ghost btn-xs btn-circle" aria-label={isInfoCollapsed ? 'Show the instructions' : 'Hide the instructions'}>
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className={`w-4 h-4 transition-transform ${isInfoCollapsed ? 'rotate-180' : ''}`}>
                                        <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 15.75l7.5-7.5 7.5 7.5" />
                                    </svg>
                                </button>
                            </div>
                            {!isInfoCollapsed && (
                                <ul className="list-disc list-inside space-y-1 mt-2">
                                    {landing && (
                                        <li><strong>Landing task:</strong> every flight gets the same take-off time (<strong>Takeoff Time</strong>) and a run is made at once, without a check. The intervals, switch times and tracker lead time do not apply.</li>
                                    )}
                                    <li>The scheduler manages all flights ending after <strong>Reschedule From</strong>. Flights before this time are untouched.</li>
                                    <li><strong>Locked Flights (🔒 / 📡):</strong>
                                        <ul className="list-disc list-inside ml-4 mt-1">
                                            <li><strong>Manual Lock (🔒):</strong> Select a flight on the timeline and press <strong>Lock / Unlock</strong> (or double-click it, or press Enter). These are never moved or deleted by the scheduler.</li>
                                            <li><strong>Tracking Started (📡):</strong> Flights where the calculator has started, or that have a track or a score, are never moved or deleted by a run. They cannot be moved or removed on the timeline either; use the contestant's own page to delete one.</li>
                                            <li><strong>Declaration (🔒):</strong> On tasks that need a declaration, a flight with a complete declaration locks itself.</li>
                                        </ul>
                                    </li>
                                    <li><strong>Unlocked Flights:</strong> Flights in the scheduling window are re-timed (they keep their own speed, wind and tracker, and their number). If a team is not selected, its unlocked flight is deleted, and so are the extra flights of a selected team. <strong>Run Scheduler</strong> first shows what it would delete, re-time and create, and asks you to confirm before it changes anything.</li>
                                    <li><strong>Flights booked by the pilots:</strong> A flight a pilot booked themselves is kept as it is and counts as a fixed flight, unless you tick "Also reschedule flights pilots booked themselves".</li>
                                    <li><strong>Manual Adjustment:</strong> After the automatic scheduling process, you can drag a flight along the timeline. It lands on a whole minute; a message offers <strong>Undo</strong>, and a warning says if the move breaks a rule the scheduler keeps (intervals, overtaking, aircraft, crew or tracker switch time), is in the past, or is outside the task's window. The move is never blocked.</li>
                                    <li><strong>Initial Scheduling:</strong> Set <strong>Takeoff Time</strong>, select all teams that will be flying, and press "Run Scheduler". This will populate all contestants.</li>
                                    <li><strong>Updates During Competition:</strong> If changes are needed (e.g. delays or roster changes):
                                        <ul className="list-disc list-inside ml-4 mt-1">
                                            <li>Lock all contestants that have already flown or whose time should not change.</li>
                                            <li>Update <strong>Takeoff Time</strong> to the desired time for the first <em>new</em> flight to be scheduled.</li>
                                            <li>Select/deselect any teams as required for the remaining flights.</li>
                                            <li>Run scheduler again.</li>
                                        </ul>
                                    </li>
                                    <li><strong>Printing:</strong> <em>Print start list</em> prints the timetable (contest, task, date and time zone at the top). The timeline is not printed. <em>Download CSV</em> gives the same list for a spreadsheet.</li>
                                </ul>
                            )}
                        </div>
                    </div>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
                <div id="scheduling-form" className="lg:col-span-1 min-w-0">
                    <div className="card bg-base-100 shadow-xl">
                        <div className="card-body">
                            <h2 className="card-title">Configuration</h2>
                            <SchedulingForm
                                contestTeams={contestTeams}
                                navigationTask={navigationTask}
                                contestId={contestId ? Number(contestId) : undefined}
                                capacityPreview={capacityPreview}
                                firstTakeoffTime={firstTakeoffTime}
                                setFirstTakeoffTime={setFirstTakeoffTime}
                                onSubmit={handleSchedule}
                                onCapacityPreviewChange={handleCapacityChange}
                                isLoading={scheduling}
                                fieldErrors={fieldErrors}
                                onFieldChange={(field) => setFieldErrors((prev) => clearFieldErrors(prev, field))}
                                onSettingsChange={(settings) => {
                                    settingsRef.current = settings;
                                }}
                            />
                            <ScheduleFeedbackPanel feedback={feedback} onDismiss={() => setFeedback(null)} />
                        </div>
                    </div>
                </div>
                <div className="lg:col-span-2 min-w-0">
                    <div id="timeline-container">
                        <div className="card bg-base-100 shadow-xl">
                            <div className="card-body">
                                <h2 className="card-title">Timeline</h2>
                                <p className="text-sm text-gray-500 mb-2">
                                    Select a flight, then drag it to move it: it lands on a whole minute and a message offers Undo. Use Lock / Unlock
                                    and Delete below, or double-click a flight to lock or unlock it. With the keyboard: Tab to the timeline, arrow keys
                                    pick a flight, Enter locks or unlocks it, Delete removes it (you are asked to confirm). A flight is also locked when
                                    tracking has started and, on tasks that need a declaration, when a complete declaration is saved. A flight that has
                                    started, or has a track or a score, cannot be moved or removed here.
                                </p>
                                <Timeline
                                    navigationTask={navigationTask}
                                    firstTakeoffTime={firstTakeoffTime}
                                    onUpdate={handleContestantUpdate}
                                    onToggleLock={handleToggleLock}
                                    onDelete={handleContestantDelete}
                                />
                            </div>
                        </div>
                    </div>
                    <div id="timetable-container" className="mt-8">
                        <ContestantTimetable navigationTask={navigationTask} />
                    </div>
                </div>
            </div>
        </div>
    );
};

export default ContestantScheduling;
