// Serialises "recover what was missed" passes. A request that arrives while a pass is running,
// or before the initial download is done, is never dropped: it stays pending until a pass starts,
// and exactly one further pass then covers every request made in the meantime.

export interface RecoveryScheduler {
    /** Ask for a recovery pass. Resolves when the passes it triggered (if any) have finished. */
    request(): Promise<void>;
    /** Mark the initial download as complete and run a pass if one was requested meanwhile. */
    markReady(): Promise<void>;
    /** Forget readiness and any pending request (a new initial download is starting). */
    reset(): void;
    isPending(): boolean;
}

export function createRecoveryScheduler(runPass: () => Promise<void>): RecoveryScheduler {
    let pending = false;
    let running = false;
    let ready = false;

    const drain = async () => {
        if (running || !ready) return;
        running = true;
        try {
            while (pending) {
                pending = false;
                await runPass();
            }
        } finally {
            running = false;
        }
    };

    return {
        request() {
            pending = true;
            return drain();
        },
        markReady() {
            ready = true;
            return drain();
        },
        reset() {
            ready = false;
            pending = false;
        },
        isPending: () => pending,
    };
}
