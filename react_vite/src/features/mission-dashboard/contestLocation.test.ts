import { contestLatLng, locatedContests, matchesMapBounds } from './contestLocation';

describe('contestLatLng', () => {
    it('gives the position of a contest', () => {
        expect(contestLatLng({ latitude: 60.8, longitude: 11.1 })).toEqual([60.8, 11.1]);
    });

    it('keeps a position on the equator', () => {
        expect(contestLatLng({ latitude: 0, longitude: 11.1 })).toEqual([0, 11.1]);
    });

    it('gives nothing without a location', () => {
        expect(contestLatLng({ latitude: null, longitude: null })).toBeNull();
        expect(contestLatLng({ latitude: undefined, longitude: undefined } as any)).toBeNull();
        expect(contestLatLng({ latitude: NaN, longitude: 11.1 })).toBeNull();
        expect(contestLatLng({ latitude: 0, longitude: 0 })).toBeNull();
    });
});

describe('locatedContests', () => {
    it('leaves out the contests without a location', () => {
        const located = { latitude: 60.8, longitude: 11.1 };
        const result = locatedContests([located, { latitude: null, longitude: null }]);
        expect(result).toEqual([{ contest: located, position: [60.8, 11.1] }]);
    });
});

describe('matchesMapBounds', () => {
    const bounds = { contains: ([lat]: [number, number]) => lat > 50 };
    it('keeps what is inside the bounds and drops what is outside', () => {
        expect(matchesMapBounds({ latitude: 60.8, longitude: 11.1 }, bounds)).toBe(true);
        expect(matchesMapBounds({ latitude: 40, longitude: 11.1 }, bounds)).toBe(false);
    });
    it('never hides a contest without a location', () => {
        expect(matchesMapBounds({ latitude: null, longitude: null }, bounds)).toBe(true);
    });
    it('keeps everything without bounds', () => {
        expect(matchesMapBounds({ latitude: 40, longitude: 11.1 }, null)).toBe(true);
    });
});
