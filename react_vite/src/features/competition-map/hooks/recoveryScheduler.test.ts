import { describe, expect, it } from 'vitest';
import { createRecoveryScheduler } from './recoveryScheduler';

function deferred() {
    let resolve!: () => void;
    const promise = new Promise<void>(r => { resolve = r; });
    return { promise, resolve };
}

describe('createRecoveryScheduler', () => {
    it('defers a request made before the initial download finished, then runs it once', async () => {
        let runs = 0;
        const s = createRecoveryScheduler(async () => { runs++; });
        await s.request();
        await s.request();
        expect(runs).toBe(0);
        expect(s.isPending()).toBe(true);
        await s.markReady();
        expect(runs).toBe(1);
        expect(s.isPending()).toBe(false);
    });

    it('does not run on markReady when nothing was requested', async () => {
        let runs = 0;
        const s = createRecoveryScheduler(async () => { runs++; });
        await s.markReady();
        expect(runs).toBe(0);
    });

    it('runs one more pass for requests that arrive during an active pass', async () => {
        const gates = [deferred(), deferred()];
        let runs = 0;
        const s = createRecoveryScheduler(async () => { await gates[runs++].promise; });
        await s.markReady();
        const first = s.request();
        expect(runs).toBe(1);
        // two reconnects while the first pass is running coalesce into a single further pass
        void s.request();
        void s.request();
        expect(s.isPending()).toBe(true);
        gates[0].resolve();
        await new Promise(r => setTimeout(r, 0));
        expect(runs).toBe(2);
        expect(s.isPending()).toBe(false);
        gates[1].resolve();
        await first;
        expect(runs).toBe(2);
    });

    it('reset clears readiness and pending requests', async () => {
        let runs = 0;
        const s = createRecoveryScheduler(async () => { runs++; });
        await s.request();
        s.reset();
        await s.markReady();
        expect(runs).toBe(0);
    });
});
