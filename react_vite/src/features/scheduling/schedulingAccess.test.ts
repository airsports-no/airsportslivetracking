import { describe, expect, it } from 'vitest';
import { accessStateOf } from './schedulingAccess';

describe('who gets the scheduling form', () => {
    it('the organiser does', () => {
        expect(accessStateOf({ userHasChangePermission: true }, { authenticated: true })).toBe('ok');
    });

    it('a visitor who is not signed in is asked to sign in, whether the server says 401 or 403', () => {
        expect(accessStateOf({ refusedWithStatus: 401 }, {})).toBe('sign-in');
        expect(accessStateOf({ refusedWithStatus: 403 }, { authenticated: false })).toBe('sign-in');
        expect(accessStateOf({ userHasChangePermission: false }, { authenticated: false })).toBe('sign-in');
    });

    it('a signed-in user without permission is told so, not asked to sign in', () => {
        expect(accessStateOf({ refusedWithStatus: 403 }, { authenticated: true })).toBe('forbidden');
        expect(accessStateOf({ refusedWithStatus: 404 }, { authenticated: true })).toBe('forbidden');
        expect(accessStateOf({ userHasChangePermission: false }, { authenticated: true })).toBe('forbidden');
    });

    it('an answer that does not say whether the user may change the contest is not a refusal', () => {
        expect(accessStateOf({ userHasChangePermission: null }, {})).toBe('ok');
        expect(accessStateOf({}, {})).toBe('ok');
    });
});
