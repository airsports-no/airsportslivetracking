// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
    extractPictureFile,
    PictureBackgroundTimeoutError,
    removePersonPictureBackground,
    waitForPictureBackground,
} from './api';

describe('removePersonPictureBackground: checking again after a timeout', () => {
    const reply = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
    const noSleep = vi.fn().mockResolvedValue(undefined);

    afterEach(() => vi.unstubAllGlobals());

    it('starts one job, and checking again waits for the same job without a new POST', async () => {
        const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
            if (init?.method === 'POST') return reply({ job_id: 'j', status_check_url: '/status?job=j' });
            return reply({ status: 'pending' });
        });
        vi.stubGlobal('fetch', fetchMock);
        let statusUrl: string | null = null;

        await expect(
            removePersonPictureBackground(1, 2, { onStarted: (url) => (statusUrl = url), sleep: noSleep })
        ).rejects.toBeInstanceOf(PictureBackgroundTimeoutError);
        expect(statusUrl).toBe('/status?job=j');
        const posts = () => fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST').length;
        expect(posts()).toBe(1);

        fetchMock.mockImplementation(async () => reply({ status: 'complete', picture: '/media/p.png' }));
        await expect(removePersonPictureBackground(1, 2, { resumeStatusUrl: statusUrl, sleep: noSleep })).resolves.toBe(
            '/media/p.png'
        );
        expect(posts()).toBe(1);
    });
});

describe('waitForPictureBackground', () => {
    const reply = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
    const noSleep = vi.fn().mockResolvedValue(undefined);

    afterEach(() => {
        vi.unstubAllGlobals();
        noSleep.mockClear();
    });

    it('keeps asking while the job is pending and returns the new picture', async () => {
        const fetchMock = vi
            .fn()
            .mockResolvedValueOnce(reply({ status: 'pending' }))
            .mockResolvedValueOnce(reply({ status: 'complete', picture: '/media/nobg_a.png' }));
        vi.stubGlobal('fetch', fetchMock);

        await expect(waitForPictureBackground('/status?job=1', noSleep)).resolves.toBe('/media/nobg_a.png');
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(noSleep).toHaveBeenCalledTimes(1);
    });

    it('throws the message the server gives when the job failed', async () => {
        vi.stubGlobal(
            'fetch',
            vi.fn().mockResolvedValue(reply({ status: 'error', message: 'The background could not be removed: no subject' }))
        );

        await expect(waitForPictureBackground('/status?job=1', noSleep)).rejects.toThrow('no subject');
    });

    it('tries again after a failed request', async () => {
        const fetchMock = vi
            .fn()
            .mockRejectedValueOnce(new Error('network'))
            .mockResolvedValueOnce(reply({}, false))
            .mockResolvedValueOnce(reply({ status: 'complete', picture: '/p.png' }));
        vi.stubGlobal('fetch', fetchMock);

        await expect(waitForPictureBackground('/status?job=1', noSleep)).resolves.toBe('/p.png');
    });

    it('gives up when the job never finishes', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply({ status: 'pending' })));

        await expect(waitForPictureBackground('/status?job=1', noSleep)).rejects.toBeInstanceOf(PictureBackgroundTimeoutError);
    });
});

describe('extractPictureFile', () => {
    it('returns undefined and leaves the entity untouched when there is no file', () => {
        const entity = { registration: 'LN-ABC', type: 'Cessna 172' };
        const result = extractPictureFile(entity, 'picture');

        expect(result).toBeUndefined();
        expect(entity).toEqual({ registration: 'LN-ABC', type: 'Cessna 172' });
    });

    it('pulls a File out of the entity and removes it, so it can travel outside the JSON payload', () => {
        const file = new File(['fake'], 'plane.jpg', { type: 'image/jpeg' });
        const entity: Record<string, unknown> = { registration: 'LN-ABC', picture: file };

        const result = extractPictureFile(entity, 'picture');

        expect(result).toBe(file);
        expect(entity).toEqual({ registration: 'LN-ABC' });
    });

    it('returns undefined for an undefined entity (e.g. a skipped copilot)', () => {
        expect(extractPictureFile(undefined, 'picture')).toBeUndefined();
    });
});
