import React, { useEffect, useReducer, useState } from 'react';
import Select from 'react-select';
import { selectStyles } from '../../../utils/selectStyles';
import { fetchContests } from '../../mission-dashboard/api';
import { Contest } from '../../mission-dashboard/types';
import * as api from '../api';
import { ImportTeamsResult } from '../types';
import { importTeamsSummary } from '../importTeamsSummary';
import { importOutcomeReducer, noOutcome } from '../importPanelOutcome';

interface ImportTeamsPanelProps {
    contestId: number;
    /** Called when an import has finished; the panel stays open to show what it did, until it is closed. */
    onImported: (result: ImportTeamsResult) => void;
    onCancel: () => void;
}

// Port of import_contest_team_from_contest (views.py) - copies every ContestTeam registered in a
// chosen source contest into this one. Source-contest choices must match import_teams' own
// visibility check (view_contest or public+featured) - omitting the isEditor filter here gets the
// same "view_contest OR public+featured" base queryset ContestViewSet.get_queryset() applies,
// rather than the narrower editor-only set (a mismatch CodeRabbit correctly flagged in review).
const ImportTeamsPanel: React.FC<ImportTeamsPanelProps> = ({ contestId, onImported, onCancel }) => {
    const [candidates, setCandidates] = useState<Contest[]>([]);
    const [sourceContestId, setSourceContestId] = useState<number | null>(null);
    const [loading, setLoading] = useState(true);
    const [submitting, setSubmitting] = useState(false);
    const [{ result, error }, dispatch] = useReducer(importOutcomeReducer, noOutcome);

    useEffect(() => {
        fetchContests({ excludeTasks: true })
            .then(contests => setCandidates(contests.filter(contest => contest.id !== contestId)))
            .catch(err => dispatch({ type: 'failed', error: (err as Error).message }))
            .finally(() => setLoading(false));
    }, [contestId]);

    const handleImport = async () => {
        if (!sourceContestId) return;
        setSubmitting(true);
        dispatch({ type: 'started' });
        try {
            const importResult = await api.importTeams(contestId, sourceContestId);
            dispatch({ type: 'succeeded', source: sourceContestId, result: importResult });
            onImported(importResult);
        } catch (err) {
            dispatch({ type: 'failed', error: (err as Error).message, source: sourceContestId });
        } finally {
            setSubmitting(false);
        }
    };

    if (loading) return <span className="loading loading-spinner"></span>;

    return (
        <div className="card bg-base-100 shadow-xl max-w-lg w-full mx-auto">
            <div className="card-body">
                <h2 className="card-title">Import teams from another contest</h2>
                <label className="form-control w-full">
                    <div className="label"><span className="label-text">Source contest</span></div>
                    <Select
                        isDisabled={submitting}
                        options={candidates.map(contest => ({ value: contest.id, label: contest.name }))}
                        onChange={selected => {
                            setSourceContestId(selected ? selected.value : null);
                            dispatch({ type: 'sourceChanged', source: selected ? selected.value : null });
                        }}
                        placeholder="Choose a contest to copy teams from"
                        classNamePrefix="my-react-select"
                        styles={selectStyles}
                    />
                </label>
                <p className="text-xs text-gray-500 mt-1">
                    Every team registered in the source contest that is not already registered here will be copied.
                    Teams that are already registered are skipped, so importing again is safe. A team whose pilot is
                    already in another team of this contest is not imported and is listed afterwards.
                </p>

                {error && <div className="alert alert-error mt-2">{error}</div>}
                {result && (
                    <div className="alert alert-success mt-2 flex-col items-start text-sm">
                        <span>{importTeamsSummary(result)}</span>
                        {result.not_imported.length > 0 && (
                            <ul className="list-disc ml-5">
                                {result.not_imported.map(item => (
                                    <li key={item.team}>
                                        {item.team}: {item.reason}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>
                )}

                <div className="card-actions justify-end mt-4">
                    <button type="button" className="btn btn-ghost" onClick={onCancel}>
                        {result ? 'Close' : 'Cancel'}
                    </button>
                    <button type="button" className="btn btn-primary" disabled={!sourceContestId || submitting} onClick={handleImport}>
                        {submitting && <span className="loading loading-spinner"></span>}
                        Import teams
                    </button>
                </div>
            </div>
        </div>
    );
};

export default ImportTeamsPanel;
