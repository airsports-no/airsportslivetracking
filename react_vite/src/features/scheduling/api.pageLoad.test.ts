import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiAccessError, fetchContestTeams, fetchNavigationTask } from './api';

vi.mock('../../urls', () => ({ reverse: (name: string) => `/api/${name}/` }));
vi.mock('../../utils/csrf', () => ({ getCookie: () => 'token' }));

afterEach(() => vi.unstubAllGlobals());

describe('loading the page', () => {
    it('asks for the contest teams with their team in one request', async () => {
        const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve([{ id: 1, team: { id: 5 } }]) });
        vi.stubGlobal('fetch', fetchMock);

        const teams = await fetchContestTeams(7);

        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(String(fetchMock.mock.calls[0][0])).toContain('nested=true');
        expect(teams[0].team.id).toBe(5);
    });

    it('says what the server refused: sign in (401) or no permission (403)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 403, json: () => Promise.resolve({}) }));
        const error = await fetchNavigationTask(1, 2).catch((e) => e);
        expect(error).toBeInstanceOf(ApiAccessError);
        expect(error.status).toBe(403);
    });
});
