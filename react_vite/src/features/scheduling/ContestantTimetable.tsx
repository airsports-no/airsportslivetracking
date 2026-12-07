import React from 'react';
import { AlertTriangle, HelpCircle } from 'lucide-react';
import { generatePath } from '../../urls';
import { explainOverlaps, OVERLAP_HELP_TEXT } from './overlapExplanations';

interface ContestantTimetableProps {
    navigationTask: any;
}

const ContestantTimetable: React.FC<ContestantTimetableProps> = ({ navigationTask }) => {
    if (!navigationTask || !navigationTask.contestant_set || navigationTask.contestant_set.length === 0) {
        return null;
    }

    const timeZone = navigationTask.time_zone || 'UTC';

    const sortedContestants = [...navigationTask.contestant_set].sort((a, b) => 
        new Date(a.takeoff_time).getTime() - new Date(b.takeoff_time).getTime()
    );

    const formatTime = (dateStr: string) => {
        if (!dateStr) return '-';
        return new Date(dateStr).toLocaleTimeString([], {
            timeZone,
            hour: '2-digit',
            minute: '2-digit',
            hour12: false
        });
    };

    const getStartTime = (contestant: any) => {
        // Try to get from gate_times if available
        if (contestant.gate_times && navigationTask.route?.waypoints?.length > 0) {
            const startGateName = navigationTask.route.waypoints[0].name;
            if (contestant.gate_times[startGateName]) {
                return contestant.gate_times[startGateName];
            }
        }
        // Fallback to calculation if gate_times or route info is missing
        const takeoff = new Date(contestant.takeoff_time);
        const minutes = contestant.minutes_to_starting_point || 0;
        return new Date(takeoff.getTime() + minutes * 60000).toISOString();
    };

    const formatDate = (dateStr: string) => {
        return new Date(dateStr).toLocaleDateString([], {
            timeZone,
            weekday: 'long',
            year: 'numeric',
            month: 'long',
            day: 'numeric'
        });
    };

    // Precomputed rather than tracked with a variable mutated while mapping over
    // sortedContestants below (React's newer render-purity checks flag reassigning a
    // render-scope variable from inside a callback as unsafe).
    const contestantDates = sortedContestants.map((c) => formatDate(c.takeoff_time));

    return (
        <div className="card bg-base-100 shadow-xl mt-8">
            <div className="card-body">
                <h2 className="card-title flex justify-between items-center">
                    <div className="flex items-center gap-2">
                        <span>Timetable</span>
                        <div className="dropdown">
                            <label tabIndex={0} className="cursor-pointer text-base-content/50 hover:text-base-content"><HelpCircle size={18} /></label>
                            <div tabIndex={0} className="dropdown-content z-[1] card card-compact w-96 p-2 shadow bg-base-100 text-base-content font-normal text-sm">
                                <div className="card-body">
                                    <p>{OVERLAP_HELP_TEXT}</p>
                                </div>
                            </div>
                        </div>
                    </div>
                    <span className="hidden print:block text-xl font-bold">{navigationTask.name}</span>
                </h2>
                <div className="overflow-x-auto w-full">
                    <table className="table table-sm w-full table-zebra">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>Contestant</th>
                                <th>Aircraft</th>
                                <th>Planning</th>
                                <th>Take-off</th>
                                <th>Start Point</th>
                                <th>Landing</th>
                                <th>Airspeed</th>
                            </tr>
                        </thead>
                        <tbody>
                            {sortedContestants.map((c, index) => {
                                const startTime = getStartTime(c);
                                const landingTime = c.landing_time_after_final_gate || c.finished_by_time;
                                
                                const planningMinutes = navigationTask.planning_time ?? 45;
                                const planningTime = new Date(new Date(c.takeoff_time).getTime() - planningMinutes * 60000).toISOString();

                                const currentDate = contestantDates[index];
                                const showDateHeader = index === 0 || currentDate !== contestantDates[index - 1];

                                return (
                                    <React.Fragment key={c.id}>
                                        {showDateHeader && (
                                            <tr className="bg-base-300 font-bold">
                                                <td colSpan={8} className="text-center py-2">
                                                    {currentDate}
                                                </td>
                                            </tr>
                                        )}
                                        <tr>
                                            <td>{c.contestant_number}</td>
                                            <td>
                                                <div className="flex items-center gap-2">
                                                    <span>{c.team.crew.member1.first_name} {c.team.crew.member1.last_name}</span>
                                                    {c.overlap_warnings && c.overlap_warnings.length > 0 && (
                                                        <>
                                                            <button 
                                                                className="text-warning cursor-pointer hover:text-warning-content transition-colors" 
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
                                            <td>{c.team.aeroplane.registration}</td>
                                            {c.adaptive_start ? (
                                                <>
                                                    <td className="text-center opacity-30">-</td>
                                                    <td className="font-mono">{formatTime(c.tracker_start_time)}</td>
                                                    <td className="font-bold text-primary italic">Adaptive</td>
                                                    <td className="font-mono">{formatTime(c.finished_by_time)}</td>
                                                </>
                                            ) : (
                                                <>
                                                    <td className="font-mono">{formatTime(planningTime)}</td>
                                                    <td className="font-mono">{formatTime(c.takeoff_time)}</td>
                                                    <td className="font-mono">{formatTime(startTime)}</td>
                                                    <td className="font-mono">{formatTime(landingTime)}</td>
                                                </>
                                            )}
                                            <td>{c.air_speed} kt</td>
                                        </tr>
                                    </React.Fragment>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    );
};

export default ContestantTimetable;
