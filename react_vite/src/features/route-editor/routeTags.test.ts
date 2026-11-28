import { describe, expect, it } from 'vitest';
import { buildRouteTags, suitsLine, filterControlsShown, routeMatchesTaskFilter, routesMadeForFirst, taskTypeKeysInUse } from './routeTags';

const subtypes = {
  a1: { coarse_family: 'precision', display_name: 'Precision' },
  a2: { coarse_family: 'anr_corridor', display_name: 'ANR' },
  a3: { coarse_family: 'airsports', display_name: 'Air Sports' },
  cima1: { coarse_family: 'airsports', display_name: 'CIMA 2.A1' },
};
const order = ['precision', 'anr_corridor', 'airsports'];
const all = new Set(Object.keys(subtypes));

describe('buildRouteTags', () => {
  it('shows only "suitable" for a route without intent', () => {
    const tags = buildRouteTags({ intended_task_types: [], compatible_task_types: ['a3', 'a1'] }, subtypes, all, order);
    expect(tags.madeFor).toEqual([]);
    expect(tags.alsoSuitable).toEqual([]);
    expect(tags.suitable.map((group) => group.family)).toEqual(['precision', 'airsports']);
  });

  it('splits made for and the other compatible families', () => {
    const tags = buildRouteTags({ intended_task_types: ['a1'], compatible_task_types: ['a1', 'a2', 'a3'] }, subtypes, all, order);
    expect(tags.madeFor).toEqual([{ family: 'precision', subtypeNames: ['Precision'], unmetNames: [] }]);
    expect(tags.alsoSuitable.map((group) => group.family)).toEqual(['anr_corridor', 'airsports']);
    expect(tags.suitable).toEqual([]);
  });

  it('marks an intended type the route does not meet yet', () => {
    const tags = buildRouteTags({ intended_task_types: ['a2'], compatible_task_types: ['a1'] }, subtypes, all, order);
    expect(tags.madeFor).toEqual([{ family: 'anr_corridor', subtypeNames: ['ANR'], unmetNames: ['ANR'] }]);
    expect(tags.alsoSuitable.map((group) => group.family)).toEqual(['precision']);
  });

  it('leaves a family that is made for out of the also suitable chips', () => {
    const tags = buildRouteTags({ intended_task_types: ['a3'], compatible_task_types: ['a3', 'cima1'] }, subtypes, all, order);
    expect(tags.madeFor[0].subtypeNames).toEqual(['Air Sports']);
    expect(tags.alsoSuitable).toEqual([]);
  });

  it('never shows a type the viewer may not see', () => {
    const visible = new Set(['a1']);
    const tags = buildRouteTags({ intended_task_types: ['cima1'], compatible_task_types: ['a1', 'cima1'] }, subtypes, visible, order);
    expect(tags.madeFor).toEqual([]);
    expect(tags.suitable.map((group) => group.family)).toEqual(['precision']);
  });
});

describe('a CIMA made-for type', () => {
  const cima = {
    ...subtypes,
    contract: { coarse_family: 'precision', display_name: '2.A3 Contract navigation with time controls', group: 'CIMA' },
    contract2: { coarse_family: 'precision', display_name: '2.A1 Precision navigation', group: 'CIMA' },
    legacy: { coarse_family: 'precision', display_name: 'Precision', group: 'Legacy' },
  };
  const everything = new Set(Object.keys(cima));

  it('is named by the type, never by its Precision family (regression)', () => {
    const tags = buildRouteTags({ intended_task_types: ['contract'], compatible_task_types: ['contract'] }, cima, everything, order);
    expect(tags.madeFor).toEqual([
      { family: 'precision', subtypeNames: ['2.A3 Contract navigation with time controls'], unmetNames: [] },
    ]);
    expect(JSON.stringify(tags.madeFor)).not.toContain('"Precision"');
    expect(tags.alsoSuitable).toEqual([]);
  });

  it('lists the family as also suitable only when another type of it suits the route', () => {
    const tags = buildRouteTags({ intended_task_types: ['contract'], compatible_task_types: ['contract', 'contract2', 'a2'] }, cima, everything, order);
    expect(tags.alsoSuitable.map((group) => group.family)).toEqual(['precision', 'anr_corridor']);
  });

  it('keeps a legacy made-for family out of also suitable', () => {
    const tags = buildRouteTags({ intended_task_types: ['legacy'], compatible_task_types: ['legacy', 'contract'] }, cima, everything, order);
    expect(tags.madeFor[0].subtypeNames).toEqual(['Precision']);
    expect(tags.alsoSuitable).toEqual([]);
  });

  it('keeps the filter and the made-for ordering on the specific key', () => {
    const route = { intended_task_types: ['contract'], compatible_task_types: ['contract'] };
    expect(routeMatchesTaskFilter(route, 'contract', 'made_for')).toBe(true);
    expect(routeMatchesTaskFilter(route, 'legacy', 'made_for')).toBe(false);
  });
});

describe('suitsLine', () => {
  const label = (family: string) => family;
  const group = (family: string) => ({ family, subtypeNames: [], unmetNames: [] });
  const base = { madeFor: [], alsoSuitable: [], suitable: [] };

  it('is null with nothing to say', () => {
    expect(suitsLine(base, label)).toBeNull();
  });

  it('says Suits for a route without intent and truncates with a count', () => {
    const line = suitsLine({ ...base, suitable: ['a', 'b', 'c', 'd', 'e'].map(group) }, label);
    expect(line).toEqual({ text: 'Suits a, b, c +2', full: 'Suits a, b, c, d, e' });
  });

  it('says Also suits when there is intent', () => {
    const line = suitsLine({ ...base, madeFor: [group('a')], alsoSuitable: [group('b')] }, label);
    expect(line?.text).toBe('Also suits b');
  });
});

describe('task type filter', () => {
  const route = { intended_task_types: ['a1'], compatible_task_types: ['a1', 'a2'] };

  it('matches on what the route suits by default and on intent in made for mode', () => {
    expect(routeMatchesTaskFilter(route, 'a2', 'suitable')).toBe(true);
    expect(routeMatchesTaskFilter(route, 'a2', 'made_for')).toBe(false);
    expect(routeMatchesTaskFilter(route, 'a1', 'made_for')).toBe(true);
    expect(routeMatchesTaskFilter(route, '', 'made_for')).toBe(true);
  });

  it('offers only the types in use for the mode', () => {
    expect([...taskTypeKeysInUse([route], 'suitable')]).toEqual(['a1', 'a2']);
    expect([...taskTypeKeysInUse([route, { compatible_task_types: ['a3'] }], 'made_for')]).toEqual(['a1']);
  });
});

describe('routesMadeForFirst', () => {
  it('puts routes made for the task first and keeps the order otherwise', () => {
    const routes = [
      { id: 1, intended_task_types: [] },
      { id: 2, intended_task_types: ['a1'] },
      { id: 3, intended_task_types: ['a2'] },
      { id: 4, intended_task_types: ['a1', 'a2'] },
    ];
    expect(routesMadeForFirst(routes, 'a1').map((route) => route.id)).toEqual([2, 4, 1, 3]);
  });
});

describe('filterControlsShown', () => {
  it('hides both with one type or none on offer and nothing in use', () => {
    expect(filterControlsShown(1, 'suitable', '')).toEqual({ mode: false, taskType: false });
    expect(filterControlsShown(0, 'suitable', '')).toEqual({ mode: false, taskType: false });
  });

  it('shows both with several types', () => {
    expect(filterControlsShown(2, 'suitable', '')).toEqual({ mode: true, taskType: true });
  });

  it('keeps the mode selector in the made-for mode with one type or none, so the user can switch back', () => {
    expect(filterControlsShown(1, 'made_for', '').mode).toBe(true);
    expect(filterControlsShown(0, 'made_for', '').mode).toBe(true);
  });

  it('keeps the task selector while a filter is active, so the user can clear it', () => {
    expect(filterControlsShown(1, 'made_for', 'a1')).toEqual({ mode: true, taskType: true });
  });
});
