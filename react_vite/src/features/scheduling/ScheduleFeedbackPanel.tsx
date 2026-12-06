import React from 'react';

export interface ScheduleFeedback {
    /** 'error': the run was refused (messages hold the reasons). 'result': it ran (notes and warnings). 'move': a flight was
        moved by hand (warnings say what the move breaks; title names the flight). */
    kind: 'error' | 'result' | 'move';
    title?: string;
    messages?: string[];
    notes?: string[];
    warnings?: string[];
}

interface ScheduleFeedbackPanelProps {
    feedback: ScheduleFeedback | null;
    onDismiss: () => void;
}

/**
 * Everything the scheduler has to say about a run, in one dismissible panel under the form: why it was refused,
 * or - for a run that worked - what to look at (clashes with other tasks, flights after the task's finish).
 */
const ScheduleFeedbackPanel: React.FC<ScheduleFeedbackPanelProps> = ({ feedback, onDismiss }) => {
    if (!feedback) return null;
    const messages = feedback.messages ?? [];
    const notes = feedback.notes ?? [];
    const warnings = feedback.warnings ?? [];
    if (feedback.kind !== 'error' && notes.length === 0 && warnings.length === 0) return null;

    const isError = feedback.kind === 'error';
    return (
        <div
            className={`alert ${isError ? 'alert-error' : warnings.length > 0 ? 'alert-warning' : 'alert-info'} mt-4 items-start text-sm`}
            role={isError ? 'alert' : 'status'}
            data-testid="schedule-feedback"
        >
            <div className="w-full">
                <div className="flex items-start justify-between gap-2">
                    <h3 className="font-bold">
                        {feedback.kind === 'move'
                            ? (feedback.title ?? 'The flight was moved - please check')
                            : isError
                              ? 'The schedule was not made'
                              : warnings.length > 0
                                ? 'Scheduled - please check'
                                : 'Scheduled'}
                    </h3>
                    <button type="button" className="btn btn-ghost btn-xs" onClick={onDismiss} aria-label="Dismiss">
                        Dismiss
                    </button>
                </div>
                <ul className="list-disc list-inside space-y-1 mt-2 max-h-64 overflow-y-auto">
                    {messages.map((message, index) => (
                        <li key={`m${index}`}>{message}</li>
                    ))}
                    {warnings.map((warning, index) => (
                        <li key={`w${index}`}>{warning}</li>
                    ))}
                    {notes.map((note, index) => (
                        <li key={`n${index}`} className="opacity-70">{note}</li>
                    ))}
                </ul>
            </div>
        </div>
    );
};

export default ScheduleFeedbackPanel;
