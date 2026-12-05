// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { readMapShown, writeMapShown } from './mapVisibility';

describe('map visibility', () => {
    beforeEach(() => window.localStorage.clear());

    it('shows the map by default', () => {
        expect(readMapShown()).toBe(true);
    });

    it('remembers a hidden map and a shown one', () => {
        writeMapShown(false);
        expect(readMapShown()).toBe(false);
        writeMapShown(true);
        expect(readMapShown()).toBe(true);
    });

    it('shows the map when storage is blocked', () => {
        const spy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
            throw new Error('blocked');
        });
        expect(readMapShown()).toBe(true);
        spy.mockRestore();
    });
});
