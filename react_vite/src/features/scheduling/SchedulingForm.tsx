import React, { useState } from 'react';
import HelpIcon from '../../components/common/HelpIcon';
import { defaultRescheduleFrom, defaultTakeoffTime, mergeTeamSelection, TeamSelection } from './schedulingDefaults';

interface SchedulingFormProps {
    contestTeams: any[];
    navigationTask: any;
    capacityPreview?: any;
    firstTakeoffTime: Date;
    setFirstTakeoffTime: (time: Date) => void;
    onSubmit: (data: any) => void;
    onCapacityPreviewChange?: (selectedTeamIds: number[], firstTakeoffIso?: string) => void;
    isLoading?: boolean;
    contestId?: number;
    /** The server's complaints about single inputs, keyed by API field name; shown next to the field. */
    fieldErrors?: Record<string, string>;
    /** Called with the API field name when the organiser edits a field, so a stale server error can be cleared. */
    onFieldChange?: (field: string) => void;
}

// An empty field is sent as empty (the server refuses it with a message), never as 0.
const asNumber = (value: string): number | '' => (value.trim() === '' ? '' : Number(value));

const FieldError: React.FC<{ message?: string; id: string }> = ({ message, id }) =>
    message ? <p id={id} className="text-error text-xs mt-1" role="alert">{message}</p> : null;

interface NumberFieldProps {
    label: string;
    help: string;
    name: string;
    value: string;
    onChange: (value: string) => void;
    min: number;
    error?: string;
    onEdit?: () => void;
}

const NumberField: React.FC<NumberFieldProps> = ({ label, help, name, value, onChange, min, error, onEdit }) => (
    <div className="form-control w-full">
        <label className="label justify-start gap-1 flex-wrap" htmlFor={`schedule-${name}`}>
            <span className="label-text">{label}</span>
            <HelpIcon text={help} />
        </label>
        <input
            id={`schedule-${name}`}
            name={name}
            type="number"
            inputMode="numeric"
            min={min}
            step={1}
            required
            className={`input input-bordered w-full ${error ? 'input-error' : ''}`}
            value={value}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `schedule-${name}-error` : undefined}
            onChange={e => { onChange(e.target.value); onEdit?.(); }}
        />
        <FieldError id={`schedule-${name}-error`} message={error} />
    </div>
);

const SchedulingForm: React.FC<SchedulingFormProps> = ({ 
    contestTeams,
    navigationTask,
    contestId,
    capacityPreview,
    firstTakeoffTime,
    setFirstTakeoffTime,
    onSubmit,
    onCapacityPreviewChange,
    isLoading = false,
    fieldErrors = {},
    onFieldChange
}) => {
    const [selectedTeamIds, setSelectedTeamIds] = React.useState<number[]>([]);
    // The numbers are kept as typed so that an empty field stays empty (and is refused) instead of turning into 0.
    const [startInterval, setStartInterval] = React.useState('5');
    const [finishInterval, setFinishInterval] = React.useState('2');
    const [aircraftSwitchTime, setAircraftSwitchTime] = React.useState('30');
    const [trackerSwitchTime, setTrackerSwitchTime] = React.useState('15');
    const [crewSwitchTime, setCrewSwitchTime] = React.useState('15');
    const [trackerLeadTime, setTrackerLeadTime] = React.useState('15');
    const [includeSelfBooked, setIncludeSelfBooked] = React.useState(false);
    const [nextTakeoffTime, setNextTakeoffTime] = useState<Date | null>(null);
    // Decided once per page visit (see the effects below); a lock toggle or a drag must not bring them back.
    const takeoffInitialised = React.useRef(false);
    const teamSelection = React.useRef<TeamSelection | null>(null);

    const timeZone = navigationTask?.time_zone || 'UTC';
    // A landing task is run at once; the option below has no effect on it
    const isLanding = !!navigationTask?.scorecard?.task_type?.includes('landing');

    const formatInTimeZone = (date: Date | null, tz: string) => {
        if (!date) return '';
        const parts = new Intl.DateTimeFormat('en-US', {
            timeZone: tz,
            year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', hour12: false
        }).formatToParts(date);
        const getPart = (type: string) => parts.find(p => p.type === type)?.value;
        return `${getPart('year')}-${getPart('month')}-${getPart('day')}T${getPart('hour')}:${getPart('minute')}`;
    };

    // The inverse of formatInTimeZone: `wallTime` ("YYYY-MM-DDTHH:mm") is a wall-clock
    // reading in `tz`, not in the browser's own timezone. `new Date(wallTime)` would parse
    // it as browser-local time, silently shifting it by the browser/contest offset whenever
    // they differ. UTC offset for `tz` is found by round-tripping a guess through Intl - the
    // same technique date-fns-tz's zonedTimeToUtc uses - since no timezone-conversion library
    // is a dependency here.
    const getTimeZoneOffsetMs = (utcMillis: number, tz: string) => {
        const parts = new Intl.DateTimeFormat('en-US', {
            timeZone: tz,
            hourCycle: 'h23',
            year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', second: '2-digit'
        }).formatToParts(new Date(utcMillis));
        const getPart = (type: string) => Number(parts.find(p => p.type === type)?.value);
        const asIfUtc = Date.UTC(getPart('year'), getPart('month') - 1, getPart('day'), getPart('hour'), getPart('minute'), getPart('second'));
        return asIfUtc - utcMillis;
    };

    const zonedWallTimeToDate = (wallTime: string, tz: string): Date => {
        const [datePart, timePart] = wallTime.split('T');
        const [year, month, day] = datePart.split('-').map(Number);
        const [hour, minute] = timePart.split(':').map(Number);
        const utcGuess = Date.UTC(year, month - 1, day, hour, minute);

        const offsetMs = getTimeZoneOffsetMs(utcGuess, tz);
        let corrected = utcGuess - offsetMs;

        // A second pass in case the offset itself changes between the guess and the
        // corrected instant (e.g. the wall time falls right around a DST transition).
        const offsetMs2 = getTimeZoneOffsetMs(corrected, tz);
        if (offsetMs2 !== offsetMs) {
            corrected = utcGuess - offsetMs2;
        }
        return new Date(corrected);
    };

    const sortedContestTeams = React.useMemo(() => {
        return [...contestTeams].sort((a, b) => {
            const nameA = `${a.team?.crew?.member1?.first_name || ''} ${a.team?.crew?.member1?.last_name || ''}`.toLowerCase();
            const nameB = `${b.team?.crew?.member1?.first_name || ''} ${b.team?.crew?.member1?.last_name || ''}`.toLowerCase();
            return nameA.localeCompare(nameB);
        });
    }, [contestTeams]);

    const existingReservedPilotIds = React.useMemo(() => {
        const ownerPersonId = navigationTask?.contest?.created_by?.person?.id ?? null;
        const ids = new Set<number>();
        for (const contestant of navigationTask?.contestant_set || []) {
            const pilotId = contestant?.team?.crew?.member1?.id;
            if (!pilotId || pilotId === ownerPersonId) continue;
            ids.add(pilotId);
        }
        return ids;
    }, [navigationTask]);

    const selectedNewPilotCount = React.useMemo(() => {
        const ownerPersonId = navigationTask?.contest?.created_by?.person?.id ?? null;
        const selectedPilotIds = new Set<number>();
        for (const ct of contestTeams) {
            if (!selectedTeamIds.includes(ct.id)) continue;
            const pilotId = ct?.team?.crew?.member1?.id;
            if (!pilotId || pilotId === ownerPersonId) continue;
            if (!existingReservedPilotIds.has(pilotId)) {
                selectedPilotIds.add(pilotId);
            }
        }
        return selectedPilotIds.size;
    }, [contestTeams, selectedTeamIds, existingReservedPilotIds, navigationTask]);

    const reservedNow = capacityPreview?.reserved_before_count ?? existingReservedPilotIds.size;
    const reservedAfterSelection = reservedNow + selectedNewPilotCount;
    const capacityLimit = capacityPreview?.contestant_limit ?? navigationTask?.contest?.access_status?.contestant_limit ?? null;
    const wouldExceed = capacityLimit !== null && reservedAfterSelection > capacityLimit;

    // Initialize firstTakeoffTime if not set
    React.useEffect(() => {
        if (navigationTask?.start_time && !firstTakeoffTime) {
            setFirstTakeoffTime(defaultRescheduleFrom(navigationTask));
        }
    }, [navigationTask, firstTakeoffTime, setFirstTakeoffTime]);

    // Takeoff Time starts at the task's own first take-off (or, for a task under way, at the earliest time a flight
    // can still be placed). Decided once: not again when the task reloads after a lock toggle or a drag.
    React.useEffect(() => {
        if (takeoffInitialised.current || !firstTakeoffTime || !navigationTask?.start_time) return;
        takeoffInitialised.current = true;
        setNextTakeoffTime(defaultTakeoffTime(navigationTask, firstTakeoffTime, new Date()));
    }, [firstTakeoffTime, navigationTask]);

    // Tick the teams that already have a flight in this task - once. Afterwards the organiser's own ticks stay as
    // they are; only teams that newly get a flight are added.
    React.useEffect(() => {
        if (navigationTask?.contestant_set && contestTeams.length > 0) {
            const merged = mergeTeamSelection(teamSelection.current, contestTeams, navigationTask.contestant_set);
            if (merged !== teamSelection.current) {
                const previousKnown = teamSelection.current?.known ?? null;
                teamSelection.current = merged;
                // Only teams that newly got a flight are added to what is ticked now: the organiser's own unticks stay.
                setSelectedTeamIds(prev =>
                    previousKnown === null
                        ? merged.selected
                        : [...prev, ...merged.known.filter(id => !previousKnown.includes(id) && !prev.includes(id))]
                );
            }
        }
    }, [navigationTask?.contestant_set, contestTeams]);

    React.useEffect(() => {
        if (onCapacityPreviewChange) {
            const firstTakeoffIso = firstTakeoffTime instanceof Date ? firstTakeoffTime.toISOString() : undefined;
            onCapacityPreviewChange(selectedTeamIds, firstTakeoffIso);
        }
    }, [selectedTeamIds, firstTakeoffTime, onCapacityPreviewChange]);

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        onSubmit({
            contest_teams: selectedTeamIds,
            first_takeoff_time: firstTakeoffTime,
            next_takeoff_time: nextTakeoffTime,
            minutes_between_contestants_at_start: asNumber(startInterval),
            minutes_between_contestants_at_finish: asNumber(finishInterval),
            minutes_for_aircraft_switch: asNumber(aircraftSwitchTime),
            minutes_for_tracker_switch: asNumber(trackerSwitchTime),
            minutes_for_crew_switch: asNumber(crewSwitchTime),
            tracker_lead_time_minutes: asNumber(trackerLeadTime),
            include_self_booked: includeSelfBooked,
        });
    };

    const handleCheckboxChange = (teamId: number) => {
        setSelectedTeamIds(prev => {
            if (prev.includes(teamId)) {
                return prev.filter(id => id !== teamId);
            } else {
                return [...prev, teamId];
            }
        });
    };

    const handleSelectAll = () => {
        setSelectedTeamIds(contestTeams.map(ct => ct.id));
    };

    const handleDeselectAll = () => {
        setSelectedTeamIds([]);
    };

    return (
        <form onSubmit={handleSubmit} className="space-y-4 max-h-[calc(100vh-200px)] overflow-y-auto overflow-x-hidden px-1">
            <div className="form-control w-full">
                <label className="label">
                    <span className="label-text font-bold">Contest Teams</span>
                    <span className="label-text-alt">
                        <button type="button" className="btn btn-xs btn-ghost" onClick={handleSelectAll}>Select All</button>
                        <button type="button" className="btn btn-xs btn-ghost" onClick={handleDeselectAll}>None</button>
                    </span>
                </label>
                {capacityLimit !== null && (
                    <div className={`alert ${wouldExceed ? 'alert-warning' : 'alert-info'} mb-3 text-sm`}>
                        <div>
                            <div className="font-bold">Pilot capacity status</div>
                            {wouldExceed ? (
                                <div>
                                    Reserved now: {reservedNow} / {capacityLimit}. If all selected teams are scheduled, the task would require {reservedAfterSelection} / {capacityLimit} guest pilot slots. Deselect teams that introduce new pilots, remove unstarted contestants, reuse an already-counted pilot, or apply a larger token or club pass. The contest owner is exempt.
                                </div>
                            ) : (
                                <div>
                                    Reserved now: {reservedNow} / {capacityLimit}. New pilot reservations from the current team selection: {selectedNewPilotCount}. The contest owner is exempt.
                                </div>
                            )}
                        </div>
                    </div>
                )}
                <div className="h-64 overflow-y-auto overflow-x-hidden border border-base-300 rounded-lg p-2 bg-base-100">
                    {sortedContestTeams.map(ct => {
                        const label = !ct.team?.crew?.member1 
                            ? `Team ${ct.id} (Loading...)`
                            : `${ct.team.crew.member1.first_name} ${ct.team.crew.member1.last_name} (${ct.team.aeroplane?.registration})`;
                        
                        return (
                            <label key={ct.id} className="flex items-start cursor-pointer justify-start gap-3 hover:bg-base-200 rounded-sm p-1 text-left">
                                <input 
                                    type="checkbox" 
                                    className="checkbox checkbox-sm checkbox-primary mt-0.5"
                                    checked={selectedTeamIds.includes(ct.id)}
                                    onChange={() => handleCheckboxChange(ct.id)}
                                />
                                <span className="label-text text-sm break-words whitespace-normal flex-1">{label}</span>
                            </label>
                        );
                    })}
                    {sortedContestTeams.length === 0 && (
                        <div className="text-center text-gray-500 py-4">
                            No teams are registered for this contest yet.{' '}
                            {contestId !== undefined && (
                                <a className="link link-primary" href={`/mission-dashboard/${contestId}`}>Register teams first</a>
                            )}
                        </div>
                    )}
                </div>
            </div>

            <div className="form-control w-full">
                <label className="label justify-start gap-1 flex-wrap" htmlFor="schedule-first_takeoff_time">
                    <span className="label-text">Reschedule From</span>
                    <HelpIcon text="Start of the scheduling window - the scheduler only manages flights ending after this time. Flights before it are left untouched. Starts at the time of your last run, or the task's first take-off." />
                    <span className="label-text-alt ml-auto">{timeZone}</span>
                </label>
                <input
                    id="schedule-first_takeoff_time"
                    type="datetime-local"
                    className={`input input-bordered w-full ${fieldErrors.first_takeoff_time ? 'input-error' : ''}`}
                    value={formatInTimeZone(firstTakeoffTime, navigationTask?.time_zone)}
                    onChange={e => {
                        const val = e.target.value;
                        if (val) {
                            const moved = zonedWallTimeToDate(val, timeZone);
                            setFirstTakeoffTime(moved);
                            onFieldChange?.('first_takeoff_time');
                            // Moving Reschedule From past Takeoff Time would make the server refuse the run.
                            setNextTakeoffTime(prev => (prev && prev < moved ? moved : prev));
                        }
                    }}
                    required
                    aria-invalid={fieldErrors.first_takeoff_time ? true : undefined}
                    aria-describedby={fieldErrors.first_takeoff_time ? 'schedule-first_takeoff_time-error' : undefined}
                />
                <FieldError id="schedule-first_takeoff_time-error" message={fieldErrors.first_takeoff_time} />
            </div>

            <div className="form-control w-full">
                <label className="label justify-start gap-1 flex-wrap" htmlFor="schedule-next_takeoff_time">
                    <span className="label-text">Takeoff Time</span>
                    <HelpIcon text="The take-off time of the first flight the scheduler places. It cannot be earlier than Reschedule From. Starts at the task's first take-off, or - when the task is already under way - at the earliest time a flight can still be placed (now plus the planning time)." />
                    <span className="label-text-alt ml-auto">{timeZone}</span>
                </label>
                <input
                    id="schedule-next_takeoff_time"
                    type="datetime-local"
                    className={`input input-bordered w-full ${fieldErrors.next_takeoff_time ? 'input-error' : ''}`}
                    value={formatInTimeZone(nextTakeoffTime, navigationTask?.time_zone)}
                    min={formatInTimeZone(firstTakeoffTime, navigationTask?.time_zone)}
                    onChange={e => {
                        const val = e.target.value;
                        if (val) {
                            setNextTakeoffTime(zonedWallTimeToDate(val, timeZone));
                            onFieldChange?.('next_takeoff_time');
                        }
                    }}
                    required
                    aria-invalid={fieldErrors.next_takeoff_time ? true : undefined}
                    aria-describedby={fieldErrors.next_takeoff_time ? 'schedule-next_takeoff_time-error' : undefined}
                />
                <FieldError id="schedule-next_takeoff_time-error" message={fieldErrors.next_takeoff_time} />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <NumberField name="minutes_between_contestants_at_start" label="Start Interval (min)" min={1}
                    help="The minimum time between two take-offs. Together with the finish interval it stops a flight from overtaking another on the route."
                    value={startInterval} onChange={setStartInterval} error={fieldErrors.minutes_between_contestants_at_start} onEdit={() => onFieldChange?.('minutes_between_contestants_at_start')} />
                <NumberField name="minutes_between_contestants_at_finish" label="Finish Interval (min)" min={1}
                    help="The minimum time between two flights reaching the finish. Together with the start interval it stops a flight from overtaking another on the route."
                    value={finishInterval} onChange={setFinishInterval} error={fieldErrors.minutes_between_contestants_at_finish} onEdit={() => onFieldChange?.('minutes_between_contestants_at_finish')} />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <NumberField name="minutes_for_aircraft_switch" label="Aircraft Switch (min)" min={0}
                    help="The time an aircraft needs between landing and taking off again with another crew."
                    value={aircraftSwitchTime} onChange={setAircraftSwitchTime} error={fieldErrors.minutes_for_aircraft_switch} onEdit={() => onFieldChange?.('minutes_for_aircraft_switch')} />
                <NumberField name="minutes_for_tracker_switch" label="Tracker Switch (min)" min={0}
                    help="The time between one flight landing and the next flight that uses the same tracker. It applies to a physical tracker and to a pilot's or co-pilot's tracking app alike: the app's tracking id counts as a tracker. Must be at least the tracker lead time."
                    value={trackerSwitchTime} onChange={setTrackerSwitchTime} error={fieldErrors.minutes_for_tracker_switch} onEdit={() => onFieldChange?.('minutes_for_tracker_switch')} />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <NumberField name="minutes_for_crew_switch" label="Crew Switch (min)" min={0}
                    help="The time a crew member needs between landing and taking off again in another team."
                    value={crewSwitchTime} onChange={setCrewSwitchTime} error={fieldErrors.minutes_for_crew_switch} onEdit={() => onFieldChange?.('minutes_for_crew_switch')} />
                <NumberField name="tracker_lead_time_minutes" label="Tracker Lead Time (min)" min={0}
                    help="How many minutes before take-off tracking starts for the crew. At most the tracker switch time."
                    value={trackerLeadTime} onChange={setTrackerLeadTime} error={fieldErrors.tracker_lead_time_minutes} onEdit={() => onFieldChange?.('tracker_lead_time_minutes')} />
            </div>

            {!isLanding && (
                <label className="flex items-start cursor-pointer justify-start gap-3 text-left" htmlFor="schedule-include_self_booked">
                    <input
                        id="schedule-include_self_booked"
                        name="include_self_booked"
                        type="checkbox"
                        className="checkbox checkbox-sm mt-0.5"
                        checked={includeSelfBooked}
                        onChange={e => setIncludeSelfBooked(e.target.checked)}
                    />
                    <span className="label-text text-sm">
                        Also reschedule flights pilots booked themselves
                        <span className="block text-xs opacity-70">
                            Without this they are kept as they are and count as fixed flights. With it they are moved like the others, and
                            deleted when their team is not ticked.
                        </span>
                    </span>
                </label>
            )}

            <button type="submit" className="btn btn-primary w-full" disabled={isLoading || wouldExceed}>
                {isLoading ? <span className="loading loading-spinner"></span> : 'Run Scheduler'}
            </button>
        </form>
    );
};

export default SchedulingForm;
