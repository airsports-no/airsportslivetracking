// Who may use the scheduling page. The server is the real guard (every request of the page needs the permission to change the
// contest); this decides what the page says instead of a form that cannot work.

export type AccessState = 'ok' | 'sign-in' | 'forbidden';

export interface AccessFacts {
    /** Whether the visitor is signed in, when the page knows (the page's configuration); undefined when it does not. */
    authenticated?: boolean;
}

/** A refused request (401/403/404) or the task's own answer about the user's permission. */
export const accessStateOf = (
    outcome: { refusedWithStatus?: number; userHasChangePermission?: boolean | null },
    facts: AccessFacts,
): AccessState => {
    const signedOut = facts.authenticated === false;
    if (outcome.refusedWithStatus !== undefined) {
        if (outcome.refusedWithStatus === 401 || signedOut) return 'sign-in';
        return 'forbidden';
    }
    if (outcome.userHasChangePermission === false) return signedOut ? 'sign-in' : 'forbidden';
    return 'ok';
};

/** The page's idea of whether the visitor is signed in. */
export const isSignedIn = (): boolean | undefined => {
    try {
        return typeof document === 'undefined' ? undefined : document.configuration?.isAuthenticated;
    } catch {
        return undefined;
    }
};

export const SIGN_IN_TEXT = 'Sign in to schedule this task.';
export const FORBIDDEN_TEXT =
    'You do not have permission to schedule this task. Scheduling needs permission to change the contest: ask the contest owner for the "change" level.';
