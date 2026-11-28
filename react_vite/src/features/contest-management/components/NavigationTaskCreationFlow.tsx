import React, { useState } from 'react';
import Select from 'react-select';
import { selectStyles } from '../../../utils/selectStyles';
import { assignContestToken } from '../../mission-dashboard/api';
import { Contest } from '../../mission-dashboard/types';
import { createContest, createNavigationTask } from '../api';
import {
    contestLocalTimeToIso,
    nextStep,
    requiredParameters,
    withParameterDefaults,
    NavigationTaskCreationEntry,
    NavigationTaskCreationStep,
} from '../navigationTaskFlow';
import { NavigationTaskDetailsFormValues } from '../schemas/navigationTaskSchema';
import { ContestCreationFormValues } from '../schemas/contestCreationSchema';
import { TaskParameters } from './TaskParametersStep';
import { TaskTemplateChoice } from '../types';
import TaskTemplateStep from './TaskTemplateStep';
import RouteSelectionStep from './RouteSelectionStep';
import ContestCreationStep from './ContestCreationStep';
import TaskParametersStep from './TaskParametersStep';
import TaskDetailsStep from './TaskDetailsStep';
import ConceptHint from '../../../components/common/ConceptHint';

interface NavigationTaskCreationFlowProps {
    entry: NavigationTaskCreationEntry;
    // Pre-known contest, when entry.kind === 'contest' (avoids an extra fetch for data the
    // caller already has - e.g. ContestDashboard already loaded it).
    initialContest?: Contest;
    onCreated: (contestId: number, navigationTaskId: number) => void;
    onCancel: () => void;
}

// Replaces both NewNavigationTaskWizard (entry: contest) and RouteToTaskWizard (entry: route) -
// see the wizard->SPA migration plan. One component parameterized by entry so the two nearly-
// identical wizards don't become two nearly-identical React flows.
const NavigationTaskCreationFlow: React.FC<NavigationTaskCreationFlowProps> = ({ entry, initialContest, onCreated, onCancel }) => {
    const [step, setStep] = useState<NavigationTaskCreationStep>('template');
    const [template, setTemplate] = useState<TaskTemplateChoice | null>(null);
    const [editableRouteId, setEditableRouteId] = useState<number | null>(entry.kind === 'route' ? entry.editableRouteId : null);
    const [contest, setContest] = useState<Contest | null>(initialContest ?? null);
    const [parameters, setParameters] = useState<TaskParameters>({});
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [warnings, setWarnings] = useState<string[]>([]);
    // Set once creation succeeds - lets a non-empty `warnings` response hold the flow open on a
    // "Continue" screen instead of onCreated() immediately unmounting this component (and its
    // warnings alert) before the user can read them.
    const [createdResult, setCreatedResult] = useState<{ contestId: number; navigationTaskId: number } | null>(null);
    // A just-created contest with token grants available to assign to it - holds the flow on an
    // optional "assign a token" interstitial (mirrors the legacy wizard's optional
    // initial_token_grant) before advancing. Only set when there's something to offer; null means
    // either no new contest was just created, or it had no available grants.
    const [pendingTokenAssignment, setPendingTokenAssignment] = useState<Contest | null>(null);
    const [selectedTokenGrantId, setSelectedTokenGrantId] = useState<number | null>(null);
    const [assigningToken, setAssigningToken] = useState(false);

    // Steps already visited, so Back returns to the previous one rather than losing the flow.
    const [stepHistory, setStepHistory] = useState<NavigationTaskCreationStep[]>([]);

    const advance = () => {
        const next = nextStep(step, entry, template?.task_type ?? null);
        if (next === 'submit') return;
        setStepHistory(history => [...history, step]);
        setStep(next);
    };

    const goBack = () => {
        const previous = stepHistory[stepHistory.length - 1];
        if (!previous) return;
        setError(null);
        setStep(previous);
        setStepHistory(history => history.slice(0, -1));
    };

    const stepLabels: Record<NavigationTaskCreationStep, string> = {
        template: 'Task type',
        contest: 'Contest',
        route: 'Route',
        parameters: 'Parameters',
        details: 'Details',
    };
    // The path this flow will take, for the progress indicator (parameters only for some types)
    const plannedSteps: NavigationTaskCreationStep[] = ['template'];
    let probe: NavigationTaskCreationStep | 'submit' = nextStep('template', entry, template?.task_type ?? null);
    while (probe !== 'submit' && plannedSteps.length < 6) {
        plannedSteps.push(probe);
        probe = nextStep(probe, entry, template?.task_type ?? null);
    }

    const handleNewContestSubmit = async (values: ContestCreationFormValues) => {
        setSubmitting(true);
        setError(null);
        try {
            const created = await createContest({
                ...values,
                start_time: contestLocalTimeToIso(values.start_time, values.time_zone),
                finish_time: contestLocalTimeToIso(values.finish_time, values.time_zone),
            });
            setContest(created);
            if (created.available_token_grants && created.available_token_grants.length > 0) {
                setPendingTokenAssignment(created);
            } else {
                advance();
            }
        } catch (err) {
            // The contest may or may not have been created - a retry here only ever tries to
            // create a *new* one, matching this step's own idempotency (unlike the old wizard's
            // done(), which rolled the whole thing back on any later failure). If contest
            // creation itself is what failed, nothing was created and retrying is safe.
            setError((err as Error).message);
        } finally {
            setSubmitting(false);
        }
    };

    const handleTokenAssignmentContinue = async () => {
        if (!pendingTokenAssignment) return;
        if (selectedTokenGrantId) {
            setAssigningToken(true);
            setError(null);
            try {
                await assignContestToken(pendingTokenAssignment.id, selectedTokenGrantId);
            } catch (err) {
                setError((err as Error).message);
                setAssigningToken(false);
                return;
            }
            setAssigningToken(false);
        }
        setPendingTokenAssignment(null);
        advance();
    };

    const handleDetailsSubmit = async (values: NavigationTaskDetailsFormValues) => {
        if (!template || !editableRouteId || !contest) return;
        setSubmitting(true);
        setError(null);
        try {
            const { qmax_policy: qmaxPolicy, ...taskValues } = values;
            const response = await createNavigationTask(contest.id, {
                ...taskValues,
                ...(qmaxPolicy ? { qmax_policy: qmaxPolicy } : {}),
                start_time: contestLocalTimeToIso(values.start_time, contest.time_zone),
                finish_time: contestLocalTimeToIso(values.finish_time, contest.time_zone),
                editable_route: editableRouteId,
                task_subtype: template.task_subtype,
                ...withParameterDefaults(template.task_type, parameters),
            });
            const responseWarnings = response.warnings ?? [];
            setWarnings(responseWarnings);
            if (responseWarnings.length > 0) {
                setCreatedResult({ contestId: contest.id, navigationTaskId: response.id });
            } else {
                onCreated(contest.id, response.id);
            }
        } catch (err) {
            setError((err as Error).message);
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="card bg-base-100 shadow-xl w-full max-w-2xl lg:max-w-3xl mx-auto">
            <div className="card-body">
                <h2 className="card-title">Add a navigation task</h2>
                {!pendingTokenAssignment && !createdResult && (
                    <ul className="steps steps-horizontal w-full text-xs mb-2">
                        {plannedSteps.map(plannedStep => (
                            <li
                                key={plannedStep}
                                className={`step ${plannedSteps.indexOf(plannedStep) <= plannedSteps.indexOf(step) ? 'step-primary' : ''}`}
                            >
                                {stepLabels[plannedStep]}
                            </li>
                        ))}
                    </ul>
                )}

                {warnings.length > 0 && (
                    <div className="alert alert-warning mb-4">
                        <ul>
                            {warnings.map((warning, index) => (
                                <li key={index}>{warning}</li>
                            ))}
                        </ul>
                    </div>
                )}
                {error && <div className="alert alert-error mb-4">{error}</div>}

                {pendingTokenAssignment ? (
                    <div>
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text">Assign an event token (optional)</span></div>
                            <Select
                                isClearable
                                options={(pendingTokenAssignment.available_token_grants ?? []).map(grant => ({
                                    value: grant.id,
                                    label: `${grant.token_type_name} (${grant.quantity_remaining} remaining)`,
                                }))}
                                onChange={selected => setSelectedTokenGrantId(selected ? selected.value : null)}
                                placeholder="No token - use the free tier"
                                classNamePrefix="my-react-select"
                                styles={selectStyles}
                            />
                        </label>
                        <div className="card-actions justify-end mt-4">
                            <button type="button" className="btn btn-primary" disabled={assigningToken} onClick={handleTokenAssignmentContinue}>
                                {assigningToken && <span className="loading loading-spinner"></span>}
                                {selectedTokenGrantId ? 'Assign token and continue' : 'Continue without a token'}
                            </button>
                        </div>
                    </div>
                ) : createdResult ? (
                    <div className="card-actions justify-end mt-4">
                        <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => onCreated(createdResult.contestId, createdResult.navigationTaskId)}
                        >
                            Continue
                        </button>
                    </div>
                ) : (
                    <>
                        {step === 'template' && (
                            <ConceptHint id="task-is-route-plus-rules" title="What is a navigation task?" className="mb-4">
                                A navigation task is one flight event: a <strong>route</strong> plus a <strong>scoring ruleset</strong> for the chosen task type.
                                Pilots are then scheduled on the task, and each scheduled pilot becomes a contestant.
                            </ConceptHint>
                        )}
                        {step === 'template' && (
                            <TaskTemplateStep
                                editableRouteId={entry.kind === 'route' ? entry.editableRouteId : undefined}
                                value={template}
                                onChange={value => {
                                    setTemplate(value);
                                    advance();
                                }}
                            />
                        )}

                        {step === 'contest' && (
                            <ContestCreationStep
                                submitting={submitting}
                                onExistingContestChosen={value => {
                                    setContest(value);
                                    advance();
                                }}
                                onNewContestSubmit={handleNewContestSubmit}
                            />
                        )}

                        {step === 'route' && template && (
                            <RouteSelectionStep
                                subtypeKey={template.subtype_key}
                                value={editableRouteId}
                                onChange={value => {
                                    setEditableRouteId(value);
                                    advance();
                                }}
                            />
                        )}

                        {step === 'parameters' && template && (
                            <>
                                <TaskParametersStep taskType={template.task_type} value={parameters} onChange={setParameters} />
                                <div className="card-actions justify-end mt-4">
                                    <button
                                        type="button"
                                        className="btn btn-primary"
                                        disabled={
                                            requiredParameters(template.task_type).includes('corridor_width') &&
                                            (parameters.corridor_width === undefined || Number.isNaN(parameters.corridor_width))
                                        }
                                        onClick={advance}
                                    >
                                        Next
                                    </button>
                                </div>
                            </>
                        )}

                        {step === 'details' && template && (
                            <TaskDetailsStep
                                taskType={template.task_type}
                                taskSubtype={template.task_subtype}
                                onSubmit={handleDetailsSubmit}
                                submitting={submitting}
                                submitLabel="Create navigation task"
                            />
                        )}

                        <div className="card-actions justify-start mt-4">
                            {stepHistory.length > 0 && (
                                <button type="button" className="btn btn-ghost" onClick={goBack}>
                                    Back
                                </button>
                            )}
                            <button type="button" className="btn btn-ghost" onClick={onCancel}>
                                Cancel
                            </button>
                        </div>
                    </>
                )}
            </div>
        </div>
    );
};

export default NavigationTaskCreationFlow;
