import type { Contest } from './types';

/** A contest's position, or null when it has none (the server sends null; 0,0 from older responses counts as none too). */
export const contestLatLng = (contest: Pick<Contest, 'latitude' | 'longitude'>): [number, number] | null => {
    const { latitude, longitude } = contest;
    if (typeof latitude !== 'number' || typeof longitude !== 'number') return null;
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
    if (latitude === 0 && longitude === 0) return null;
    return [latitude, longitude];
};

/** The contests that can be drawn on a map, with their positions. */
export const locatedContests = <T extends Pick<Contest, 'latitude' | 'longitude'>>(
    contests: T[],
): { contest: T; position: [number, number] }[] =>
    contests.flatMap(contest => {
        const position = contestLatLng(contest);
        return position ? [{ contest, position }] : [];
    });

/** Whether the list's map filter keeps the contest: one without a location can't be placed on the map, so it is never hidden by it. */
export const matchesMapBounds = (
    contest: Pick<Contest, 'latitude' | 'longitude'>,
    bounds: { contains: (position: [number, number]) => boolean } | null,
): boolean => {
    if (!bounds) return true;
    const position = contestLatLng(contest);
    return position === null || bounds.contains(position);
};
