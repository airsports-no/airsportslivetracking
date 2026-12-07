/**
 * A flight that has flown or is flying: the calculator has started, it has finished, or the flight has passed the starting or
 * finish gate (so it has a track and a score). The timeline offers neither to move nor to remove such a flight; the
 * contestant's own page is where one is deleted.
 */
export const hasFlown = (contestant: any): boolean => {
    // has_flown is the server's own rule (also a score, an uploaded track or received positions); the track flags are what an
    // older response, or one that was not made for the page, carries.
    if (contestant?.has_flown) return true;
    const track = contestant?.contestanttrack;
    return Boolean(
        track &&
            (track.calculator_started || track.calculator_finished || track.passed_starting_gate || track.passed_finish_gate)
    );
};

/** The question asked before a flight is removed on the timeline. */
export const deleteQuestion = (contestant: any, timeZone: string): string => {
    const pilot = contestant?.team?.crew?.member1;
    const name = pilot ? `${pilot.first_name} ${pilot.last_name}`.trim() : 'this flight';
    const time = contestant?.takeoff_time
        ? new Date(contestant.takeoff_time).toLocaleTimeString([], { timeZone, hour: '2-digit', minute: '2-digit' })
        : '';
    const aircraft = contestant?.team?.aeroplane?.registration;
    return (
        `Delete flight #${contestant?.contestant_number} ${name}` +
        `${aircraft ? ` (${aircraft})` : ''}${time ? `, take-off ${time} ${timeZone}` : ''}? This cannot be undone.`
    );
};
