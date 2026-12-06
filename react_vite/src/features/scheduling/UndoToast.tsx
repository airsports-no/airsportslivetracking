import React, { useEffect } from 'react';

interface UndoToastProps {
    /** Changes with every move: a new move starts the countdown again. */
    id: number;
    message: string;
    onUndo: () => void;
    onDismiss: () => void;
    /** How long it stays, in milliseconds. */
    duration?: number;
}

/** One toast after a flight was moved on the timeline, with the button that puts it back. */
const UndoToast: React.FC<UndoToastProps> = ({ id, message, onUndo, onDismiss, duration = 15000 }) => {
    useEffect(() => {
        const timer = setTimeout(onDismiss, duration);
        return () => clearTimeout(timer);
    }, [id, duration, onDismiss]);

    return (
        <div className="toast toast-bottom toast-center z-[9999] print:hidden" data-testid="undo-toast">
            <div className="alert alert-info shadow-lg flex flex-wrap items-center gap-2" role="status">
                <span className="text-sm">{message}</span>
                <button type="button" className="btn btn-sm btn-primary" onClick={onUndo}>
                    Undo
                </button>
                <button type="button" className="btn btn-sm btn-ghost" onClick={onDismiss} aria-label="Dismiss">
                    ✕
                </button>
            </div>
        </div>
    );
};

export default UndoToast;
