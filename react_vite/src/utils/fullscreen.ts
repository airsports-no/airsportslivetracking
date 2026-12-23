// Element fullscreen with feature detection. iPhone Safari has no element fullscreen at all
// (requestFullscreen is undefined), iPad Safari only has the webkit-prefixed API.

type FullscreenElement = HTMLElement & { webkitRequestFullscreen?: () => Promise<void> | void };
type FullscreenDocument = Document & {
  webkitFullscreenElement?: Element | null;
  webkitExitFullscreen?: () => Promise<void> | void;
  webkitFullscreenEnabled?: boolean;
};

export function isFullscreenSupported(): boolean {
  if (typeof document === 'undefined') return false;
  const doc = document as FullscreenDocument;
  const el = document.documentElement as FullscreenElement;
  const hasRequest = typeof el.requestFullscreen === 'function' || typeof el.webkitRequestFullscreen === 'function';
  return hasRequest && doc.fullscreenEnabled !== false && doc.webkitFullscreenEnabled !== false;
}

export function getFullscreenElement(): Element | null {
  const doc = document as FullscreenDocument;
  return doc.fullscreenElement ?? doc.webkitFullscreenElement ?? null;
}

export async function requestElementFullscreen(element: HTMLElement | null): Promise<void> {
  if (!element) return;
  const el = element as FullscreenElement;
  if (typeof el.requestFullscreen === 'function') {
    await el.requestFullscreen();
  } else if (typeof el.webkitRequestFullscreen === 'function') {
    await el.webkitRequestFullscreen();
  }
}

export async function exitFullscreen(): Promise<void> {
  const doc = document as FullscreenDocument;
  if (typeof doc.exitFullscreen === 'function') {
    await doc.exitFullscreen();
  } else if (typeof doc.webkitExitFullscreen === 'function') {
    await doc.webkitExitFullscreen();
  }
}

/** Subscribes to fullscreen changes (standard and webkit-prefixed); returns an unsubscribe function. */
export function onFullscreenChange(handler: () => void): () => void {
  document.addEventListener('fullscreenchange', handler);
  document.addEventListener('webkitfullscreenchange', handler);
  return () => {
    document.removeEventListener('fullscreenchange', handler);
    document.removeEventListener('webkitfullscreenchange', handler);
  };
}
