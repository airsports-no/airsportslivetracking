import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./api', () => ({
    fetchContest: vi.fn(),
    fetchContestResults: vi.fn(),
}));

import * as api from './api';
import { useMissionDashboardStore } from './store';

describe('refreshContestAfterSettingsSaved', () => {
    beforeEach(() => {
        vi.resetAllMocks();
        useMissionDashboardStore.setState({ contestsById: {}, results: {} });
    });

    it('replaces both the cached contest and the cached leaderboard results', async () => {
        useMissionDashboardStore.setState({
            contestsById: { 7: { id: 7, name: 'Old' } as never },
            results: { 7: { total: 'old' } as never },
        });
        vi.mocked(api.fetchContest).mockResolvedValue({ id: 7, name: 'New' } as never);
        vi.mocked(api.fetchContestResults).mockResolvedValue({ total: 'new' } as never);

        await useMissionDashboardStore.getState().refreshContestAfterSettingsSaved(7);

        expect(api.fetchContest).toHaveBeenCalledWith(7);
        expect(api.fetchContestResults).toHaveBeenCalledWith(7);
        expect(useMissionDashboardStore.getState().contestsById[7]).toEqual({ id: 7, name: 'New' });
        expect(useMissionDashboardStore.getState().results[7]).toEqual({ total: 'new' });
    });
});
