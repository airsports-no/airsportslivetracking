// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchContestantScoreData, fetchNavigationTask, fetchPhotos } from './api';
import { fetchContestant, fetchNavigationTask as fetchSchedulingNavigationTask } from '../scheduling/api';

vi.mock('../../urls', () => ({ reverse: (name: string, ...args: unknown[]) => `/api/${name}/${args.join('/')}/` }));
vi.mock('../../utils/csrf', () => ({ getCookie: () => 'token' }));

const okFetch = () => vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve({}) });

afterEach(() => vi.unstubAllGlobals());

describe("the organiser's view of a task", () => {
    it('is asked for only by pages for organisers', async () => {
        const fetchMock = okFetch();
        vi.stubGlobal('fetch', fetchMock);

        await fetchNavigationTask(1, 2);
        await fetchNavigationTask(1, 2, { organiserView: true });

        expect(String(fetchMock.mock.calls[0][0])).not.toContain('organiser_view');
        expect(String(fetchMock.mock.calls[1][0])).toContain('organiser_view=true');
    });

    it('is asked for by the scheduling page for the task and a contestant', async () => {
        const fetchMock = okFetch();
        vi.stubGlobal('fetch', fetchMock);

        await fetchSchedulingNavigationTask(1, 2);
        await fetchSchedulingNavigationTask(1, 2, true);
        await fetchContestant(1, 2, 3);
        await fetchContestant(1, 2, 3, true);

        const urls = fetchMock.mock.calls.map((call) => String(call[0]));
        expect(urls.map((url) => url.includes('organiser_view=true'))).toEqual([false, true, false, true]);
    });
});

describe("the task's photos", () => {
    it('are the public list unless the photo management page asks for the organiser view', async () => {
        const fetchMock = okFetch();
        vi.stubGlobal('fetch', fetchMock);

        await fetchPhotos(1, 2, undefined, 'observation');
        await fetchPhotos(1, 2, undefined, undefined, { organiserView: true });

        expect(String(fetchMock.mock.calls[0][0])).not.toContain('organiser_view');
        expect(String(fetchMock.mock.calls[0][0])).toContain('kind=observation');
        expect(String(fetchMock.mock.calls[1][0])).toContain('organiser_view=true');
    });
});

describe('the score data', () => {
    it('is asked for in format 6, without the hidden data the old copies had', async () => {
        const fetchMock = okFetch();
        vi.stubGlobal('fetch', fetchMock);

        await fetchContestantScoreData(1, 2, 3, 5, 6, false);

        expect(String(fetchMock.mock.calls[0][0])).toContain('5-6-f6s0');
    });
});
