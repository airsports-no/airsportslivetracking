import React, { useState, useEffect } from 'react';
import CreatableSelect from 'react-select/creatable';
import { selectStyles } from '../../../utils/selectStyles';
import { Contest, MyParticipatingContest, Club, Aircraft, Copilot, RegisterTeamPayload, ScheduleFlightPayload, MyContestTeam, Team } from '../types';
import * as api from '../api';
import { Contestant } from '../../competition-map/types';
import { useMissionDashboardStore } from '../store';
import PersonPicker from '../../../components/common/PersonPicker';
import { PersonOption, personOptionFromPerson } from '../../../components/common/personOption';
import ConceptHint from '../../../components/common/ConceptHint';
import HelpIcon from '../../../components/common/HelpIcon';
import { ScheduleFlightSkeletonCard } from './ScheduleFlightSkeleton';
import { embedClient, FlightMode, impliedFlightMode, policyAcceptsMode } from '../../../utils/simulatorPolicy';

const formatInTimeZone = (date: Date, timeZone: string) => {
    const parts = new Intl.DateTimeFormat('en-US', {
        timeZone: timeZone || 'UTC',
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', hour12: false
    }).formatToParts(date);
    const p = (type: string) => parts.find(it => it.type === type)?.value;
    return `${p('year')}-${p('month')}-${p('day')}T${p('hour')}:${p('minute')}`;
};

const getContestTimeWithOffset = (dateStr: string, timeZone: string): string => {
    const d = new Date(dateStr + ':00Z');
    const parts = new Intl.DateTimeFormat('en-US', {
        timeZone: timeZone || 'UTC',
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
    }).formatToParts(d);
    const p = (type: string) => parseInt(parts.find(it => it.type === type)!.value);
    const localInTZ = Date.UTC(p('year'), p('month') - 1, p('day'), p('hour'), p('minute'), p('second'));
    const diffMinutes = (localInTZ - d.getTime()) / 60000;
    const absDiff = Math.abs(diffMinutes);
    const hours = Math.floor(absDiff / 60);
    const minutes = absDiff % 60;
    const sign = diffMinutes >= 0 ? '+' : '-';
    const offset = `${sign}${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`;
    return `${dateStr}:00${offset}`;
};

interface ScheduleFlightFormProps {
    contest: Contest;
    navigationTaskId: number;
    myContestTeams: MyContestTeam[];
    onClose: (warnings?: string[]) => void;
    /** Called instead of onClose after a successful registration (Cancel still uses onClose). */
    onRegistered?: (warnings?: string[], contestant?: Contestant) => void;
}

const ScheduleFlightForm: React.FC<ScheduleFlightFormProps> = ({ contest, navigationTaskId, myContestTeams, onClose, onRegistered }) => {
    const { clubs, aircrafts, fetchClubs, fetchAircrafts } = useMissionDashboardStore();
    const [prefillRegistration, setPrefillRegistration] = useState<MyParticipatingContest | null>(null);
    const [loadingPrefillData, setLoadingPrefillData] = useState<boolean>(false);

    // Form state
    const [copilot, setCopilot] = useState<PersonOption | null>(null);
    const [aircraft, setAircraft] = useState<string>('');
    const [airspeed, setAirspeed] = useState<number>(65);
    const [club, setClub] = useState<string>('');
    
    const [startTime, setStartTime] = useState<string>(() => {
        const future = new Date(new Date().getTime() + 60 * 60 * 1000);
        return formatInTimeZone(future, contest.time_zone);
    });
    const [windSpeed, setWindSpeed] = useState<number>(0);
    const [windDirection, setWindDirection] = useState<number>(0);
    const [adaptiveStart, setAdaptiveStart] = useState<boolean>(false);
    // The MSFS client and the phone apps embed this page and are recognised by the server; on the website the pilot must choose.
    const clientFlightMode = impliedFlightMode(embedClient());
    const [flightMode, setFlightMode] = useState<FlightMode | ''>('');

    const [loading, setLoading] = useState<boolean>(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const fetchPrefillData = async () => {
            setLoadingPrefillData(true);
            setError(null);
            let registrationToPrefill: MyParticipatingContest | null = null;

            const existingContestTeamRegistration = myContestTeams.find(mct => mct.contest === contest.id);
            if (existingContestTeamRegistration) {
                try {
                    const teamData = await api.fetchTeam(existingContestTeamRegistration.team);
                    registrationToPrefill = {
                        id: existingContestTeamRegistration.id,
                        air_speed: existingContestTeamRegistration.air_speed,
                        tracking_service: existingContestTeamRegistration.tracking_service,
                        tracking_device: existingContestTeamRegistration.tracking_device,
                        tracker_device_id: existingContestTeamRegistration.tracker_device_id,
                        contest: contest,
                        team: teamData,
                        can_edit: true, // Assuming default
                    };
                } catch (err) {
                    setError(`Failed to load team data for prefill: ${(err as Error).message}`);
                }
            }
            setPrefillRegistration(registrationToPrefill);
            setLoadingPrefillData(false);
        };

        fetchPrefillData();
    }, [contest, myContestTeams]);

    useEffect(() => {
        if (prefillRegistration) {
            setCopilot(prefillRegistration.team.crew.member2 ? personOptionFromPerson(prefillRegistration.team.crew.member2) : null);
            setAircraft(prefillRegistration.team.aeroplane.registration || '');
            setAirspeed(prefillRegistration.air_speed || 65);
            setClub(prefillRegistration.team.club?.name || '');
        } else {
            setCopilot(null);
            setAircraft('');
            setAirspeed(65);
            setClub('');
        }
    }, [prefillRegistration]);

    useEffect(() => {
        const promise = Promise.all([
            fetchClubs(),
            fetchAircrafts(),
        ]);
        promise.catch(err => {
            setError(err.message);
            console.error("Fetching autocomplete data:", err);
        });
    }, [fetchClubs, fetchAircrafts]);
    
    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!aircraft.trim() || !club.trim()) {
            setError('Aircraft registration and club are required.');
            return;
        }
        if (!(airspeed > 0)) {
            setError('Airspeed must be greater than 0 knots.');
            return;
        }
        if (!clientFlightMode && !flightMode) {
            setError('Choose whether you will fly a real aircraft or in a flight simulator.');
            return;
        }
        setLoading(true);
        setError(null);

        try {
            let currentPrefill = prefillRegistration;

            // If we don't have prefill data, check if we're actually already registered 
            // (could happen if a previous attempt partially succeeded)
            if (!currentPrefill) {
                const teams = await api.fetchMyContestTeams();
                const existing = teams.find(mct => mct.contest === contest.id);
                if (existing) {
                    const teamData = await api.fetchTeam(existing.team);
                    currentPrefill = {
                        id: existing.id,
                        air_speed: existing.air_speed,
                        tracking_service: existing.tracking_service,
                        tracking_device: existing.tracking_device,
                        tracker_device_id: existing.tracker_device_id,
                        contest: contest,
                        team: teamData,
                        can_edit: true,
                    };
                    setPrefillRegistration(currentPrefill);
                }
            }

            let contestTeamId: number | undefined = currentPrefill?.id;

            const currentRegistrationDetails = {
                club_name: club,
                aircraft_registration: aircraft,
                airspeed: airspeed,
                copilot_id: copilot?.value ?? null,
            };

            let registrationDetailsChanged = false;
            if (currentPrefill) {
                const existingRegistrationDetails = {
                    club_name: currentPrefill.team.club?.name || '',
                    aircraft_registration: currentPrefill.team.aeroplane.registration || '',
                    airspeed: currentPrefill.air_speed,
                    copilot_id: currentPrefill.team.crew.member2?.id || null,
                };
                registrationDetailsChanged = JSON.stringify(currentRegistrationDetails) !== JSON.stringify(existingRegistrationDetails);
            }
            
            if (currentPrefill && registrationDetailsChanged) {
                // Edit in place: withdrawing is refused while the team has future flights, and a failed
                // re-register after a successful withdraw would leave the pilot without a team.
                const registrationPayload: RegisterTeamPayload = {
                    contestId: contest.id,
                    ...currentRegistrationDetails,
                };
                const registrationResponse = await api.updateContestRegistration({
                    ...registrationPayload,
                    contestTeamId: currentPrefill.id,
                });
                contestTeamId = registrationResponse.id;
                
                const teamData = await api.fetchTeam(registrationResponse.team);
                setPrefillRegistration({
                    ...registrationResponse,
                    contest: contest,
                    team: teamData,
                    can_edit: true,
                });
            } else if (!currentPrefill) {
                const registrationPayload: RegisterTeamPayload = {
                    contestId: contest.id,
                    ...currentRegistrationDetails,
                };
                const registrationResponse = await api.registerForContest(registrationPayload);
                contestTeamId = registrationResponse.id;

                const teamData = await api.fetchTeam(registrationResponse.team);
                setPrefillRegistration({
                    ...registrationResponse,
                    contest: contest,
                    team: teamData,
                    can_edit: true,
                });
            }

            if(contestTeamId) {
                const schedulePayload: ScheduleFlightPayload = {
                    contest_team: contestTeamId,
                    starting_point_time: getContestTimeWithOffset(startTime, contest.time_zone),
                    adaptive_start: adaptiveStart,
                    wind_speed: windSpeed,
                    wind_direction: windDirection,
                    ...(clientFlightMode || !flightMode ? {} : { flight_mode: flightMode }),
                };
                const result = await api.scheduleFlight(contest.id, navigationTaskId, schedulePayload);
                const warnings = result?.overlap_warnings?.length ? result.overlap_warnings : undefined;
                if (onRegistered) onRegistered(warnings, result);
                else onClose(warnings);
            } else {
                setError("Failed to obtain contest team ID for scheduling flight.");
                console.error("Failed to obtain contest team ID for scheduling flight:");
            }
            
        } catch (err) {
            setError((err as Error).message);
            console.error("Scheduling flight failed:", err);
        } finally {
            setLoading(false);
        }
    };

    // The task being booked (the contest may have been loaded without its tasks, then the title names the contest only)
    const navigationTask = contest.navigationtask_set?.find((task) => task.pk === navigationTaskId);

    if (loadingPrefillData) {
        return <ScheduleFlightSkeletonCard title={`Book start time for ${navigationTask ? `${navigationTask.name} in ${contest.name}` : contest.name}`} />;
    }

    return (
        <div className="card bg-base-100 shadow-xl max-w-2xl mx-auto">
            <div className="card-body">
                <h2 className="card-title">
                    Book start time for {navigationTask ? `${navigationTask.name} in ${contest.name}` : contest.name}
                </h2>
                <ConceptHint id="registration-two-steps" title="Two steps to fly in a contest">
                    <ol className="list-decimal list-inside">
                        <li><strong>Register your team</strong>: you, an optional co-pilot and your aircraft. Once per contest; done automatically below if you have not yet.</li>
                        <li><strong>Book a start time</strong> for this task. Your flight order is emailed to you afterwards.</li>
                    </ol>
                </ConceptHint>
                <form onSubmit={handleSubmit} className="space-y-4">
                    <>
                        <div className="divider">Team Registration</div>
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text">Co-pilot (optional)</span></div>
                            <PersonPicker
                                kind="person"
                                value={copilot}
                                onChange={setCopilot}
                                placeholder="Type a name to search"
                            />
                        </label>
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text">Aircraft Registration *</span></div>
                            <CreatableSelect
                                options={aircrafts.map(a => ({ value: a.registration, label: a.registration }))}
                                value={aircraft ? { value: aircraft, label: aircraft } : null}
                                onChange={selectedOption => setAircraft(selectedOption ? selectedOption.value : '')}
                                isClearable
                                placeholder="Select or type aircraft registration"
                                classNamePrefix="my-react-select"
                                styles={selectStyles}
                            />
                        </label>
                         <label className="form-control w-full">
                            <div className="label"><span className="label-text">Airspeed (knots)</span></div>
                            <input type="number" required min={1} value={airspeed} onChange={e => setAirspeed(e.target.value === '' ? 0 : parseInt(e.target.value))} className="input input-bordered w-full" />
                        </label>
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text">Club *</span></div>
                            <CreatableSelect
                                options={clubs.map(c => ({ value: c.name, label: c.name }))}
                                value={club ? { value: club, label: club } : null}
                                onChange={selectedOption => setClub(selectedOption ? selectedOption.value : '')}
                                isClearable
                                placeholder="Select or type club"
                                classNamePrefix="my-react-select"
                                styles={selectStyles}
                            />
                        </label>
                    </>
                    
                    <div className="divider">Flight Details</div>
                    {!clientFlightMode && (
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text">How will you fly this? *</span></div>
                            <select
                                required
                                className="select select-bordered w-full"
                                value={flightMode}
                                onChange={e => setFlightMode(e.target.value as FlightMode | '')}
                            >
                                <option value="" disabled>Choose…</option>
                                <option value="real" disabled={!policyAcceptsMode(navigationTask?.simulator_policy, 'real')}>
                                    In a real aircraft (tracked by the app or a tracker)
                                </option>
                                <option value="simulator" disabled={!policyAcceptsMode(navigationTask?.simulator_policy, 'simulator')}>
                                    In a flight simulator
                                </option>
                            </select>
                            <div className="label">
                                <span className="label-text-alt text-base-content/70 whitespace-normal">
                                    {navigationTask?.simulator_policy === 'not_allowed' && 'This task does not accept flights flown in a simulator. '}
                                    {navigationTask?.simulator_policy === 'simulator_only' && 'This task is for flight simulators only. '}
                                    Choose carefully: if you choose a real aircraft and then fly in a simulator, your simulator positions are ignored and your flight is not recorded.
                                    If you choose a simulator and then fly a real aircraft, your tracker and app positions are ignored.
                                    {navigationTask?.simulator_policy === 'allowed' && ' Simulator flights are marked as such in the results.'}
                                </span>
                            </div>
                        </label>
                    )}
                    <label className="form-control w-full">
                        <div className="label"><span className="label-text inline-flex items-center">Starting Point Time ({contest.time_zone || 'UTC'})
                            <HelpIcon text="When you plan to fly over the starting gate, in the contest's local time. Your take-off is calculated from this." />
                        </span></div>
                        <input type="datetime-local" required value={startTime} onChange={e => setStartTime(e.target.value)} className="input input-bordered w-full" />
                    </label>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text inline-flex items-center">Wind Speed (knots, 0-40)<HelpIcon text="Forecast wind, used to calculate your planned times." /></span></div>
                            <input type="number" min={0} max={40} value={windSpeed} onChange={e => setWindSpeed(e.target.value === '' ? 0 : parseInt(e.target.value))} className="input input-bordered w-full" />
                        </label>
                        <label className="form-control w-full">
                            <div className="label"><span className="label-text inline-flex items-center">Wind Direction (degrees, 0-360)<HelpIcon text="Direction the wind blows from, in degrees." /></span></div>
                            <input type="number" min={0} max={360} value={windDirection} onChange={e => setWindDirection(e.target.value === '' ? 0 : parseInt(e.target.value))} className="input input-bordered w-full" />
                        </label>
                    </div>
                    <div className="form-control">
                        <label className="label cursor-pointer">
                            <span className="label-text inline-flex items-center">
                                Adaptive Start
                                <div className="tooltip tooltip-right" data-tip="If adaptive start is selected, your start time will be set to the nearest whole minute you cross the 10 NM long line going through the starting gate anywhere between one hour before and one hour after the selected starting point time (see the FAQ at airsports.no/faq).">
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" className="stroke-current shrink-0 w-4 h-4 ml-2"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                                </div>
                            </span> 
                            <input type="checkbox" checked={adaptiveStart} onChange={e => setAdaptiveStart(e.target.checked)} className="checkbox checkbox-primary" />
                        </label>
                    </div>

                    {error && <div className="alert alert-error mt-4">{error}</div>}

                    <div className="card-actions justify-end">
                        <button type="button" onClick={() => onClose()} className="btn btn-ghost">Cancel</button>
                        <button type="submit" className="btn btn-primary" disabled={loading}>
                            {loading && <span className="loading loading-spinner"></span>}
                            Book start time
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default ScheduleFlightForm;
