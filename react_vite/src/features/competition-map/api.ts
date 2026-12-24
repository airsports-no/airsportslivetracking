import type { NavigationTask, PaginatedTrackResponse, ContestantScoreData, PhotoObservation } from './types';
import { reverse } from '../../urls';
import { getCookie } from '../../utils/csrf';

type ErrorMessage = string | string[];

async function getErrorMessages(response: Response): Promise<ErrorMessage> {
  try {
    const errorData = await response.json();
    if (Array.isArray(errorData) && errorData.every(item => typeof item === 'string')) {
      return errorData;
    } else if (typeof errorData === 'object' && errorData !== null && 'detail' in errorData) {
      return errorData.detail;
    }
    return JSON.stringify(errorData); // Fallback to stringifying the whole object
  } catch {
    return response.statusText; // Fallback to status text if JSON parsing fails
  }
}

export interface NavigationTaskFilters {
  pks?: number[];
  startTimeGte?: string;
  finishTimeLte?: string;
}

/**
 * The organiser's own view of a task: with the gates the task keeps hidden and the tracker device ids. The server gives
 * it only to those who may change the contest (anybody else gets the public view, the same for everybody, which the
 * live map uses); pages for organisers ask for it.
 */
export const ORGANISER_VIEW_PARAMETER = 'organiser_view';

export interface NavigationTaskRequestOptions extends Omit<NavigationTaskFilters, 'pks'> {
  organiserView?: boolean;
}

export async function fetchNavigationTask(contestId: number, navigationTaskId: number, filters?: NavigationTaskRequestOptions): Promise<NavigationTask> {
  const url = new URL(reverse('navigationtasks-detail', contestId, navigationTaskId), window.location.origin);
  if (filters?.organiserView) {
    url.searchParams.set(ORGANISER_VIEW_PARAMETER, 'true');
  }
  if (filters?.startTimeGte) {
    url.searchParams.set('start_time__gte', filters.startTimeGte);
  }
  if (filters?.finishTimeLte) {
    url.searchParams.set('finish_time__lte', filters.finishTimeLte);
  }
  const res = await fetch(url.toString(), {
    cache: 'no-store',
    headers: { 'Accept': 'application/json' }
  });
  if (!res.ok) {
    const errorMessages = await getErrorMessages(res);
    const error = new Error(`Failed to fetch navigation task ${navigationTaskId}: ${errorMessages}`) as any;
    error.status = res.status;
    throw error;
  }
  return res.json();
}

export async function fetchNavigationTasks(contestId: number, filters?: NavigationTaskFilters): Promise<NavigationTask[]> {
  const url = new URL(reverse('navigationtasks-list', contestId), window.location.origin);
  if (filters?.pks?.length) {
    url.searchParams.set('pks', filters.pks.join(','));
  }
  if (filters?.startTimeGte) {
    url.searchParams.set('start_time__gte', filters.startTimeGte);
  }
  if (filters?.finishTimeLte) {
    url.searchParams.set('finish_time__lte', filters.finishTimeLte);
  }

  const res = await fetch(url.toString(), {
    headers: { 'Accept': 'application/json' }
  });
  if (!res.ok) {
    const errorMessages = await getErrorMessages(res);
    throw new Error(`Failed to fetch navigation tasks for contest ${contestId}: ${errorMessages}`);
  }
  return res.json();
}

export async function fetchContestantPaginatedTrack(contestId: number, navigationTaskId: number, contestantId: number, cursor?: string | null): Promise<PaginatedTrackResponse> {
  const url = new URL(reverse('contestants-paginated-track-data', contestId, navigationTaskId, contestantId), window.location.origin);
  if (cursor) url.searchParams.set('cursor', cursor);
  const res = await fetch(url.toString(), { headers: { 'Accept': 'application/json' } });
  if (!res.ok) {
    const errorMessages = await getErrorMessages(res);
    throw new Error(`Failed to fetch track for contestant ${contestantId}: ${errorMessages}`);
  }
  return res.json();
}

/**
 * The shape of the score data, part of its versioned URL like the server's SCORE_DATA_FORMAT (display/viewsets.py) that
 * it must equal: a finished flight's copy cached for a year before a field was added is then not asked for again.
 */
export const SCORE_DATA_FORMAT = 6;

export async function fetchContestantScoreData(contestId: number, navigationTaskId: number, contestantId: number, trackVersion?: number, scoreVersion?: number, displaySecrets?: boolean): Promise<ContestantScoreData> {
  // When the caller already knows the contestant's current track/score version (it's part of
  // every contestant returned by the navigation task fetch), request the versioned URL so the
  // CDN treats each version as a distinct cacheable object instead of long-caching one URL that
  // goes stale the moment a finished contestant is rescored. Falls back to the unversioned route
  // when the version isn't known yet.
  // The task's display_secrets is part of the version too (the server leaves secret gates out of the data when it is
  // off), so a copy cached under the other setting is not asked for.
  const url = (trackVersion !== undefined && scoreVersion !== undefined && displaySecrets !== undefined)
    ? reverse('contestants-score-data-versioned', contestId, navigationTaskId, contestantId, `${trackVersion}-${scoreVersion}-f${SCORE_DATA_FORMAT}s${displaySecrets ? 1 : 0}`)
    : reverse('contestants-score-data', contestId, navigationTaskId, contestantId);
  const res = await fetch(url, {
    headers: { 'Accept': 'application/json' }
  });
  if (!res.ok) {
    const errorMessages = await getErrorMessages(res);
    throw new Error(`Failed to fetch score data for contestant ${contestantId}: ${errorMessages}`);
  }
  return res.json();
}

export async function fetchContestantSlice(contestantId: number, minuteIndex: number, count: number = 1, trackVersion?: number): Promise<any[]> {
  // When the caller already knows the contestant's current track_version (it's part of every
  // contestant returned by the navigation task fetch), request the versioned URL so the CDN
  // treats each version as a distinct cacheable object instead of long-caching one URL that
  // goes stale the moment a contestant's calculator is restarted. Falls back to the
  // unversioned route when the version isn't known yet.
  const basePath = trackVersion !== undefined
    ? `/api/v1/contestant/${contestantId}/slice/${minuteIndex}/${trackVersion}/`
    : `/api/v1/contestant/${contestantId}/slice/${minuteIndex}/`;
  const url = new URL(basePath, window.location.origin);
  if (count > 1) {
    url.searchParams.set('count', count.toString());
  }
  const res = await fetch(url.toString(), {
    headers: { 'Accept': 'application/json' }
  });
  if (!res.ok) {
    const errorMessages = await getErrorMessages(res);
    throw new Error(`Failed to fetch slice for contestant ${contestantId}: ${errorMessages}`);
  }
  return res.json();
}

export function makeWebSocket(navigationTaskId: number): WebSocket {
  const { host, protocol } = window.location;
  const wsProtocol = protocol === 'https:' ? 'wss' : 'ws';
  // Assuming the ws path is not part of django-js-reverse
  return new WebSocket(`${wsProtocol}://${host}/ws/tracks/${navigationTaskId}/`);
}

/**
 * The task's photos. The public list (the live map's) has no decoys or unknown-leg photos and, while the task hides its
 * secrets, no positions of the observation photos; the photo management page asks for the organiser's own view.
 */
export async function fetchPhotos(
    contestId: number,
    navigationTaskId: number,
    contestantId?: number,
    kind?: 'observation',
    options?: { organiserView?: boolean },
): Promise<any[]> {
    const url = new URL(reverse('navigationtasks-photos', contestId, navigationTaskId), window.location.origin);
    if (options?.organiserView) {
        url.searchParams.set(ORGANISER_VIEW_PARAMETER, 'true');
    }
    if (contestantId !== undefined) {
        url.searchParams.set('contestant', String(contestantId));
    }
    if (kind) {
        url.searchParams.set('kind', kind);
    }
    const res = await fetch(url.toString());
    if (!res.ok) {
        throw new Error(`Failed to fetch photos: ${res.statusText}`);
    }
    return res.json();
}

export async function createPhoto(photoData: any): Promise<any> {
    const url = reverse('photos-list');
    const res = await fetch(url, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken')!
        },
        body: JSON.stringify(photoData)
    });
    if (!res.ok) {
        throw new Error(`Failed to create photo: ${res.statusText}`);
    }
    return res.json();
}

export async function updatePhoto(photoId: number, photoData: any): Promise<any> {
    const url = reverse('photos-detail', photoId);
    const res = await fetch(url, {
        method: 'PATCH',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken')!
        },
        body: JSON.stringify(photoData)
    });
    if (!res.ok) {
        throw new Error(`Failed to update photo: ${res.statusText}`);
    }
    return res.json();
}

export async function deletePhoto(photoId: number): Promise<void> {
    const url = reverse('photos-detail', photoId);
    const res = await fetch(url, {
        method: 'DELETE',
        headers: {
            'X-CSRFToken': getCookie('csrftoken')!
        }
    });
    if (!res.ok) {
        throw new Error(`Failed to delete photo: ${res.statusText}`);
    }
}

export async function uploadPhotoFile(photoId: number, file: File): Promise<any> {
    const url = reverse('photos-detail', photoId);
    const formData = new FormData();
    formData.append('file', file);
    const res = await fetch(url, {
        method: 'PATCH',
        headers: {
            'X-CSRFToken': getCookie('csrftoken')!
        },
        body: formData
    });
    if (!res.ok) {
        throw new Error(`Failed to upload photo: ${res.statusText}`);
    }
    return res.json();
}

export async function revertPhotoToSatellite(photoId: number): Promise<any> {
    const url = reverse('photos-revert', photoId);
    const res = await fetch(url, {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCookie('csrftoken')!
        }
    });
    if (!res.ok) {
        throw new Error(`Failed to revert photo: ${res.statusText}`);
    }
    return res.json();
}

export async function fetchContestDetails(contestId: number): Promise<any> {
    const url = reverse("contests-detail", contestId);
    const res = await fetch(url);
    if (!res.ok) {
        const errorMessages = await getErrorMessages(res);
        throw new Error(`Failed to fetch contest details: ${errorMessages}`);
    }
    return await res.json();
}

export async function fetchDisclaimerHtml(): Promise<string> {
    const isLocal = window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';
    // If we are local, we might be serving both from the same port, or we just want to try the same origin
    // In production, we explicitly want to fetch from the marketing domain.
    const disclaimerUrl = isLocal ? '/terms_and_conditions/' : 'https://airsports.no/terms_and_conditions/';

    const res = await fetch(disclaimerUrl);
    if (!res.ok) {
        const errorMessages = await getErrorMessages(res);
        throw new Error(`Failed to fetch disclaimer: ${errorMessages}`);
    }
    const html = await res.text();
    
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, 'text/html');
    
    // Extract styles and links from the head
    const styleTags = Array.from(doc.head.querySelectorAll('style'));
    const linkTags = Array.from(doc.head.querySelectorAll('link[rel="stylesheet"]'));
    const stylesHtml = styleTags.map(tag => tag.outerHTML).join('');
    const linksHtml = linkTags.map(tag => tag.outerHTML).join('');

    // Extract body content
    const bodyContent = doc.body.innerHTML;

    return stylesHtml + linksHtml + bodyContent;
}


export async function fetchPhotoObservations(contestantId: number): Promise<PhotoObservation[]> {
    const url = reverse('all-contestants-photo-observations', contestantId);
    const res = await fetch(url, { cache: 'no-store', headers: { 'Accept': 'application/json' } });
    if (!res.ok) {
        const errorMessages = await getErrorMessages(res);
        throw new Error(`Failed to fetch photo observations: ${errorMessages}`);
    }
    return res.json();
}
