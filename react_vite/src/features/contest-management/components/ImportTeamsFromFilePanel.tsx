import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, Upload } from 'lucide-react';
import {
    TeamFileResult,
    TeamFileRow,
    canConfirmImport,
    checkSummaryText,
    checkTeamsFile,
    importSummaryText,
    importTeamsFile,
    planText,
    teamsFileTemplateUrl,
} from '../teamFileImport';

interface ImportTeamsFromFilePanelProps {
    contestId: number;
    // Called after an import that made at least one team (with its one-line summary), so the team list can refresh.
    onImported: (summary: string) => void;
    onClose: () => void;
}

const COLUMN_HELP: { name: string; text: string }[] = [
    { name: 'pilot_first_name, pilot_last_name', text: "Required. The pilot's name." },
    { name: 'pilot_email', text: 'Required. If this address already belongs to somebody in the system, that person is used and not changed.' },
    { name: 'copilot_first_name, copilot_last_name, copilot_email', text: 'Optional: all three or none.' },
    { name: 'aircraft_registration', text: 'Required, for example LN-ABC. An existing aircraft with the same registration is reused as it is.' },
    { name: 'aircraft_type, aircraft_colour', text: 'Optional. Only used for a new aircraft.' },
    { name: 'club', text: 'Required. The club name, spelled exactly; an existing club is reused as it is.' },
    { name: 'club_country', text: 'Optional. Country code (NO) or name. Only used for a new club.' },
    { name: 'airspeed', text: 'Optional. Planned airspeed in knots; empty means 70.' },
    { name: 'tracking_device', text: 'Optional: pilot_app (default), copilot_app, either_app or device (hardware tracker).' },
    { name: 'tracker_device_id', text: 'Required when tracking_device is device.' },
    { name: 'tracking_service', text: 'Optional: airsports (default) or flymaster.' },
];

const STATUS_BADGE: Record<TeamFileRow['status'], { className: string; label: string }> = {
    ready: { className: 'badge-success', label: 'Ready' },
    imported: { className: 'badge-success', label: 'Imported' },
    already_registered: { className: 'badge-info', label: 'Already registered' },
    error: { className: 'badge-error', label: 'Needs fixing' },
};

export const TeamFileTable: React.FC<{ rows: TeamFileRow[] }> = ({ rows }) => (
    <div className="overflow-x-auto">
        <table className="table table-xs sm:table-sm">
            <thead>
                <tr>
                    <th>Row</th>
                    <th>Pilot</th>
                    <th>Status</th>
                    <th>What happens / why not</th>
                </tr>
            </thead>
            <tbody>
                {rows.map(row => (
                    <tr key={row.row} data-testid={`team-file-row-${row.row}`}>
                        <td>{row.row}</td>
                        <td>
                            {row.pilot_name}
                            {row.copilot_name && <div className="text-xs opacity-70">+ {row.copilot_name}</div>}
                        </td>
                        <td>
                            <span className={`badge badge-sm whitespace-nowrap ${STATUS_BADGE[row.status].className}`}>
                                {STATUS_BADGE[row.status].label}
                            </span>
                        </td>
                        <td className="whitespace-normal">
                            {row.errors.map(error => (
                                <div key={error} className="text-error">{error}</div>
                            ))}
                            {planText(row) && <div>{planText(row)}</div>}
                            {row.notice && <div className="text-xs opacity-70">{row.notice}</div>}
                            {row.notices.map(notice => (
                                <div key={notice} className="text-xs opacity-70">{notice}</div>
                            ))}
                        </td>
                    </tr>
                ))}
            </tbody>
        </table>
    </div>
);

// Import teams from a CSV file: choose the file, check it (nothing is saved), then import. The
// server reads and validates the file again on import, so the table below is only a preview.
const ImportTeamsFromFilePanel: React.FC<ImportTeamsFromFilePanelProps> = ({ contestId, onImported, onClose }) => {
    const [file, setFile] = useState<File | null>(null);
    // The check result together with the file it was made for: it is only valid while that file is the chosen one.
    const [checked, setChecked] = useState<{ file: File; data: TeamFileResult } | null>(null);
    const [result, setResult] = useState<TeamFileResult | null>(null);
    const [busy, setBusy] = useState<'checking' | 'importing' | null>(null);
    const [error, setError] = useState<string | null>(null);
    const dialogRef = useRef<HTMLDialogElement>(null);
    const currentFile = useRef<File | null>(null);
    const check = checked && checked.file === file ? checked.data : null;

    // A native modal dialog: focus moves in, Tab stays inside, and Escape asks to close. Focus goes back to the
    // button that opened it when the panel goes away.
    useEffect(() => {
        const dialog = dialogRef.current;
        const opener = document.activeElement as HTMLElement | null;
        if (dialog) {
            if (typeof dialog.showModal === 'function') dialog.showModal();
            else dialog.setAttribute('open', '');
        }
        return () => {
            if (dialog?.open && typeof dialog.close === 'function') dialog.close();
            opener?.focus?.();
        };
    }, []);

    const chooseFile = (chosen: File | null) => {
        currentFile.current = chosen;
        setFile(chosen);
        setChecked(null);
        setResult(null);
        setError(null);
    };

    const handleCheck = async () => {
        if (!file) return;
        const requested = file;
        setBusy('checking');
        setError(null);
        setResult(null);
        try {
            const data = await checkTeamsFile(contestId, requested);
            // An answer for a file that is no longer the chosen one is thrown away.
            if (currentFile.current === requested) setChecked({ file: requested, data });
        } catch (err) {
            if (currentFile.current === requested) {
                setChecked(null);
                setError((err as Error).message);
            }
        } finally {
            setBusy(null);
        }
    };

    const handleImport = async () => {
        if (!file || !check || !canConfirmImport(check) || !check.fingerprint) return;
        setBusy('importing');
        setError(null);
        try {
            const imported = await importTeamsFile(contestId, file, check.fingerprint);
            setResult(imported);
            setChecked(null);
            if (imported.summary.imported > 0) onImported(importSummaryText(imported.summary));
        } catch (err) {
            setError((err as Error).message);
        } finally {
            setBusy(null);
        }
    };

    const requestClose = () => {
        if (busy === null) onClose();
    };

    return (
        <dialog
            ref={dialogRef}
            role="dialog"
            className="modal"
            aria-modal="true"
            aria-labelledby="import-teams-file-title"
            onCancel={event => {
                event.preventDefault();
                requestClose();
            }}
        >
            <div className="modal-box max-w-4xl w-full">
                <h2 id="import-teams-file-title" className="card-title">
                    <FileSpreadsheet size={20} /> Import teams from a file
                </h2>
                <p className="text-sm">
                    Fill in one row per team in a spreadsheet, save it as CSV (UTF-8) and upload it. You see what would happen to
                    every row before anything is saved.
                </p>
                <div>
                    <a className="btn btn-outline btn-sm" href={teamsFileTemplateUrl(contestId)} download>
                        <Download size={16} /> Download the template
                    </a>
                </div>
                <details className="collapse collapse-arrow bg-base-200">
                    <summary className="collapse-title text-sm font-semibold">What goes in each column</summary>
                    <div className="collapse-content text-sm">
                        <p className="mb-2">
                            The first row holds the column names (upper or lower case, spaces or underscores do not matter). Other
                            columns are ignored. Up to 500 teams and 1 MB per file.
                        </p>
                        <ul className="space-y-1">
                            {COLUMN_HELP.map(column => (
                                <li key={column.name}>
                                    <code className="text-xs break-words">{column.name}</code>: {column.text}
                                </li>
                            ))}
                        </ul>
                    </div>
                </details>

                <div className="flex flex-col sm:flex-row gap-2 sm:items-center">
                    <input
                        type="file"
                        accept=".csv,text/csv,text/plain"
                        className="file-input file-input-bordered file-input-sm w-full sm:max-w-sm"
                        aria-label="Team file"
                        disabled={busy !== null}
                        onChange={event => chooseFile(event.target.files?.[0] ?? null)}
                    />
                    <button type="button" className="btn btn-primary btn-sm" disabled={!file || busy !== null} onClick={handleCheck}>
                        {busy === 'checking' ? <span className="loading loading-spinner loading-xs"></span> : <Upload size={16} />}
                        Check file
                    </button>
                </div>

                {error && (
                    <div className="alert alert-error" role="alert">
                        <AlertTriangle size={18} />
                        <span>{error}</span>
                    </div>
                )}

                {check && (
                    <div className="space-y-2">
                        <div className={`alert ${check.summary.error > 0 ? 'alert-warning' : 'alert-success'}`}>
                            <span className="font-semibold" data-testid="check-summary">{checkSummaryText(check.summary)}</span>
                        </div>
                        {check.file_notices.map(notice => (
                            <div key={notice} className="text-xs opacity-70">{notice}</div>
                        ))}
                        {check.summary.error > 0 && (
                            <p className="text-sm">Rows that need fixing are skipped. You can import the ready rows now and fix the others in the file afterwards.</p>
                        )}
                        <TeamFileTable rows={check.rows} />
                    </div>
                )}

                {result && (
                    <div className="space-y-2">
                        <div className={`alert ${result.summary.error > 0 ? 'alert-warning' : 'alert-success'}`}>
                            <CheckCircle2 size={18} />
                            <span className="font-semibold" data-testid="import-summary">{importSummaryText(result.summary)}</span>
                        </div>
                        <TeamFileTable rows={result.rows.filter(row => row.status !== 'imported')} />
                    </div>
                )}

                <div className="modal-action mt-2">
                    <button type="button" className="btn btn-ghost" disabled={busy !== null} onClick={requestClose}>
                        Close
                    </button>
                    <button
                        type="button"
                        className="btn btn-primary"
                        disabled={!canConfirmImport(check) || busy !== null}
                        onClick={handleImport}
                    >
                        {busy === 'importing' && <span className="loading loading-spinner"></span>}
                        {check ? `Import ${check.summary.ready} ${check.summary.ready === 1 ? 'team' : 'teams'}` : 'Import'}
                    </button>
                </div>
            </div>
        </dialog>
    );
};

export default ImportTeamsFromFilePanel;
