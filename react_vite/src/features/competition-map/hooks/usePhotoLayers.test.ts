// @vitest-environment jsdom
import { describeObservation, observationColour, photoPosition } from './usePhotoLayers';
import type { PhotoObservation } from '../types';

// What everybody gets while the task hides secrets: no error and no projections (the server leaves them out)
const publicObservation: PhotoObservation = {
  id: 1,
  contestant: 2,
  photo: 3,
  photo_name: 'A',
  time: '2026-08-01T10:00:00Z',
  latitude: 60,
  longitude: 11,
  scored: true,
  status: 'ok',
  score_fraction: 1,
  points: -5,
};

describe('describeObservation', () => {
  it('says nothing about the error when the public data has none', () => {
    const text = describeObservation(publicObservation);
    expect(text).not.toContain('NaN');
    expect(text).not.toContain('mm');
    expect(text).not.toContain('undefined');
    expect(text).toContain('Score fraction: 1');
    expect(text).toContain('Points: -5.0');
  });

  it('shows the error when it is there', () => {
    const text = describeObservation({ ...publicObservation, error_mm: 1.23, error_m: 246.4 });
    expect(text).toContain('1.2 mm (246 m) along track');
  });

  it('copes with an error in millimetres alone', () => {
    const text = describeObservation({ ...publicObservation, error_mm: 0.5, error_m: null });
    expect(text).toContain('0.5 mm along track');
    expect(text).not.toContain('NaN');
  });

  it('still says when the mark was out of track', () => {
    expect(describeObservation({ ...publicObservation, status: 'out_of_track', score_fraction: 0 })).toContain('Out of track');
  });

  it('colours by the score fraction, which stays public', () => {
    expect(observationColour(publicObservation)).toBe('#16a34a');
  });
});

describe('photoPosition', () => {
  const picture = { id: 1, name: 'A', file: '/media/photos/a.png' };

  it('places nothing when the public data has no position (the task hides secrets)', () => {
    expect(photoPosition(picture)).toBeNull();
    expect(photoPosition({ ...picture, latitude: null, longitude: null, compiled_coordinates: null })).toBeNull();
    expect(photoPosition({ ...picture, compiled_coordinates: [] as unknown as [number, number] })).toBeNull();
  });

  it('never places a photo at 0,0 for a half position', () => {
    expect(photoPosition({ ...picture, latitude: 60 })).toBeNull();
    expect(photoPosition({ ...picture, latitude: Number.NaN, longitude: 11 })).toBeNull();
  });

  it('uses the photo position, or the compiled one before it, when they are there', () => {
    expect(photoPosition({ ...picture, latitude: 60, longitude: 11 })).toEqual([60, 11]);
    expect(photoPosition({ ...picture, latitude: 60, longitude: 11, compiled_coordinates: [12, 61] })).toEqual([61, 12]);
  });
});
