// What a conflict between flights means, by the kind of conflict the server reports in `overlapping_tasks[].reason`
// ("Tracker collision", "Aircraft collision", "Pilot collision", "Copilot collision", comma separated).

export const OVERLAP_EXPLANATIONS: Record<string, string> = {
    'Tracker collision':
        'The tracker is shared by multiple contestants, causing simultaneous active flights in different tasks. ' +
        'To prevent data contamination, when a contestant crosses the start line, any earlier overlapping flights ' +
        'are automatically terminated.',
    'Aircraft collision':
        'The aircraft is also used by a flight in another task at the same time, so both flights cannot take place. ' +
        'Move one of the flights.',
    'Pilot collision':
        'The pilot is also flying in another task at the same time, so both flights cannot take place. ' +
        'Move one of the flights.',
    'Copilot collision':
        'The co-pilot is also flying in another task at the same time, so both flights cannot take place. ' +
        'Move one of the flights.',
};

export const OVERLAP_HELP_TEXT =
    'A warning triangle means that the tracker, aircraft, pilot or co-pilot of the contestant is also used by a ' +
    'flight in another task at an overlapping time. Open it to see which kind of conflict it is and which tasks ' +
    'are involved.';

/** The explanations that fit the given conflicts (`overlapping_tasks` of a contestant), each kind once. */
export const explainOverlaps = (overlappingTasks: { reason?: string }[] | undefined): string[] => {
    const kinds: string[] = [];
    for (const task of overlappingTasks ?? []) {
        for (const kind of (task.reason ?? '').split(',').map((part) => part.trim())) {
            if (kind && !kinds.includes(kind)) kinds.push(kind);
        }
    }
    const explanations = kinds.map((kind) => OVERLAP_EXPLANATIONS[kind]).filter(Boolean);
    return explanations.length > 0
        ? explanations
        : ['This contestant shares a tracker, aircraft or crew member with a flight in another task at the same time.'];
};
