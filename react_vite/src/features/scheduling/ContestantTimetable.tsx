import React, { useMemo } from 'react';
import { AlertTriangle, HelpCircle } from 'lucide-react';
import { generatePath } from '../../urls';
import { explainOverlaps, OVERLAP_HELP_TEXT } from './overlapExplanations';
import { buildStartList, startListHeading } from './startList';
import { knownZone } from './timeZone';

interface ContestantTimetableProps {
    navigationTask: any;
}

const ContestantTimetable: React.FC<ContestantTimetableProps> = ({ navigationTask }) => {
    const timeZone = knownZone(navigationTask?.time_zone);
    const contestants = navigationTask?.contestant_set;

    // The same rows as the printout and the CSV file
    const startList = useMemo(() => buildStartList({ ...navigationTask, contestant_set: contestants ?? [] }, timeZone), [navigationTask, contestants, timeZone]);
    const heading = useMemo(() => startListHeading(navigationTask, timeZone, startList.rows), [navigationTask, timeZone, startList]);

    if (!navigationTask || !contestants || contestants.length === 0) {
        return null;
    }

    const byId = new Map<number, any>(contestants.map((c: any) => [c.id, c]));
    const { rows, multiDay, hasAdaptive } = startList;

    return (
        <div className="card bg-base-100 shadow-xl mt-8">
            <div className="card-body">
                <h2 className="card-title flex justify-between items-center">
                    <div className="flex items-center gap-2">
                        <span>Timetable</span>
                        <div className="dropdown">
                            <label tabIndex={0} className="cursor-pointer text-base-content/50 hover:text-base-content"><HelpCircle size={18} /></label>
                            <div tabIndex={0} className="dropdown-content z-[1] card card-compact w-72 sm:w-96 p-2 shadow bg-base-100 text-base-content font-normal text-sm">
                                <div className="card-body">
                                    <p>{OVERLAP_HELP_TEXT}</p>
                                </div>
                            </div>
                        </div>
                    </div>
                </h2>
                {/* What the printout starts with: the page's own title is not printed */}
                <div id="print-heading" className="hidden print:block">
                    <h1>
                        {heading.contest ? `${heading.contest} - ` : ''}
                        {heading.task}
                    </h1>
                    <p>
                        {heading.date} - Times in {heading.zone}
                    </p>
                </div>
                {/* On screen the date of a one-day list (a longer list has its date column) */}
                {!multiDay && heading.date && (
                    <p className="text-sm opacity-70 print:hidden" data-testid="timetable-date">
                        {heading.date}
                    </p>
                )}
                <div className="overflow-x-auto w-full">
                    <table className="table table-sm w-full table-zebra start-list" aria-label={`Start list of ${heading.task}`}>
                        <thead>
                            <tr>
                                <th>#</th>
                                {multiDay && <th>Date</th>}
                                <th>Pilot</th>
                                <th>Navigator</th>
                                <th>Aircraft</th>
                                <th>Tracker</th>
                                <th>Planning</th>
                                <th>Take-off</th>
                                <th>Start point</th>
                                <th>Landing</th>
                                <th>Airspeed</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => {
                                const c = byId.get(row.id);
                                return (
                                    <tr key={row.id}>
                                        <td>{row.number}</td>
                                        {multiDay && <td className="whitespace-nowrap">{row.date}</td>}
                                        <td>
                                            <div className="flex items-center gap-2">
                                                <span>{row.pilot}</span>
                                                {row.overlapWarnings && c && (
                                                    <>
                                                        <button
                                                            type="button"
                                                            className="text-warning cursor-pointer hover:text-warning-content transition-colors print:hidden"
                                                            aria-label={`Show the conflicts of flight ${row.number}`}
                                                            onClick={() => (document.getElementById(`overlap_modal_${c.id}`) as HTMLDialogElement)?.showModal()}
                                                        >
                                                            <AlertTriangle size={14} />
                                                        </button>
                                                        <dialog id={`overlap_modal_${c.id}`} className="modal text-left">
                                                            <div className="modal-box">
                                                                <form method="dialog">
                                                                    <button className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2">✕</button>
                                                                </form>
                                                                <h3 className="font-bold text-lg flex items-center gap-2 text-warning">
                                                                    <AlertTriangle /> Overlapping Contestants
                                                                </h3>
                                                                {explainOverlaps(c.overlapping_tasks).map((text, idx) => (
                                                                    <p key={idx} className="py-2 text-sm">{text}</p>
                                                                ))}
                                                                {c.overlapping_tasks && c.overlapping_tasks.length > 0 && (
                                                                    <>
                                                                        <p className="font-bold text-sm">Conflicting Tasks:</p>
                                                                        <ul className="list-disc list-inside mt-2 text-sm">
                                                                            {c.overlapping_tasks.map((task: any, idx: number) => (
                                                                                <li key={idx}>
                                                                                    {task.task_id == null || task.contest_id == null ? (
                                                                                        <span>Another task you do not have access to</span>
                                                                                    ) : (
                                                                                        <a href={generatePath('NAVIGATION_TASK_DETAIL', { contestId: task.contest_id, navigationTaskId: task.task_id })} className="link link-primary" target="_blank" rel="noopener noreferrer">
                                                                                            {task.task_name}
                                                                                        </a>
                                                                                    )}
                                                                                    {task.reason ? <span className="opacity-70"> ({task.reason.toLowerCase()})</span> : null}
                                                                                </li>
                                                                            ))}
                                                                        </ul>
                                                                    </>
                                                                )}
                                                            </div>
                                                            <form method="dialog" className="modal-backdrop">
                                                                <button>close</button>
                                                            </form>
                                                        </dialog>
                                                    </>
                                                )}
                                            </div>
                                        </td>
                                        <td>{row.navigator}</td>
                                        <td className="whitespace-nowrap">
                                            {row.registration}
                                            {row.aircraftType ? <span className="opacity-70"> {row.aircraftType}</span> : null}
                                        </td>
                                        <td>{row.tracker}</td>
                                        {row.adaptive ? (
                                            <>
                                                <td className="text-center opacity-50">-</td>
                                                <td className="font-mono italic whitespace-nowrap" title="Adaptive start: no fixed take-off time. Tracking opens at this time.">
                                                    from {row.trackingFrom}
                                                </td>
                                                <td className="font-bold text-primary italic">Adaptive</td>
                                                <td className="font-mono italic whitespace-nowrap" title="Tracking ends at this time.">by {row.landing}</td>
                                            </>
                                        ) : (
                                            <>
                                                <td className="font-mono">{row.planning}</td>
                                                <td className="font-mono">{row.takeoff}</td>
                                                <td className="font-mono">{row.startPoint}</td>
                                                <td className="font-mono">{row.landing}</td>
                                            </>
                                        )}
                                        <td className="whitespace-nowrap">{row.airSpeed ? `${row.airSpeed} kt` : ''}</td>
                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
                {hasAdaptive && (
                    <p className="text-xs opacity-70">
                        Adaptive start: the pilot starts when they choose, so there is no take-off time. "from" is when tracking opens and
                        "by" is when it ends.
                    </p>
                )}
            </div>
        </div>
    );
};

export default ContestantTimetable;
