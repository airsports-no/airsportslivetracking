const KEY = 'missionDashboard.mapShown';

// Whether the dashboard's contest map is shown: remembered per browser, shown until the pilot hides it.
export const readMapShown = (): boolean => {
    try {
        return window.localStorage.getItem(KEY) !== 'false';
    } catch {
        return true;
    }
};

export const writeMapShown = (shown: boolean): void => {
    try {
        window.localStorage.setItem(KEY, String(shown));
    } catch {
        // Storage can be blocked: the choice then lasts until the page is left
    }
};
