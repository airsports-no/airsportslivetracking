import { contestLatLng, locatedContests } from './contestLocation';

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
