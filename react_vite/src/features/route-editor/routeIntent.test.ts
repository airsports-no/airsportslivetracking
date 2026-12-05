import { describe, expect, it } from 'vitest';
import { applyGuideChoice, applyManualTick, emptyIntent, intentForLoadedRoute } from './routeIntent';

describe('route intent', () => {
  it('starts empty and gets the guide task added', () => {
    expect(applyGuideChoice(emptyIntent(), 'precision')).toEqual({ types: ['precision'], guideChosen: 'precision' });
  });

  it('replaces the previous guide choice when the task changes', () => {
    const first = applyGuideChoice(emptyIntent(), 'precision');
    expect(applyGuideChoice(first, 'anr')).toEqual({ types: ['anr'], guideChosen: 'anr' });
  });

  it('keeps what the author ticked by hand when the guide task changes', () => {
    let intent = applyGuideChoice(emptyIntent(), 'precision');
    intent = applyManualTick(intent, 'landing', true);
    intent = applyGuideChoice(intent, 'anr');
    expect(intent.types.sort()).toEqual(['anr', 'landing']);
  });

  it('keeps a guide choice the author then ticked by hand', () => {
    let intent = applyGuideChoice(emptyIntent(), 'precision');
    intent = applyManualTick(intent, 'precision', true);
    intent = applyGuideChoice(intent, 'anr');
    expect(intent.types.sort()).toEqual(['anr', 'precision']);
  });

  it('does not take over a type that was already ticked', () => {
    let intent = applyManualTick(emptyIntent(), 'precision', true);
    intent = applyGuideChoice(intent, 'precision');
    expect(intent.guideChosen).toBeNull();
    expect(applyGuideChoice(intent, 'anr').types.sort()).toEqual(['anr', 'precision']);
  });

  it('removes the guide choice when the guide is left, and an unticked type stays gone', () => {
    let intent = applyGuideChoice(emptyIntent(), 'precision');
    expect(applyGuideChoice(intent, null)).toEqual(emptyIntent());
    intent = applyManualTick(intent, 'precision', false);
    expect(intent.types).toEqual([]);
    expect(applyGuideChoice(intent, 'anr').types).toEqual(['anr']);
  });
});

describe('intent of a loaded route', () => {
  it('keeps the persisted guide ownership across save and load, so a new task replaces it', () => {
    const chosen = applyGuideChoice(emptyIntent(['landing']), 'legacy_precision');
    const loaded = intentForLoadedRoute(chosen.types, chosen.guideChosen, undefined);
    expect(loaded).toEqual(chosen);
    expect(applyGuideChoice(loaded, 'legacy_anr_corridor').types.sort()).toEqual(['landing', 'legacy_anr_corridor']);
    expect(applyGuideChoice(loaded, null).types).toEqual(['landing']);
  });

  it('persisted "no guide type" means the types are the author\'s, whatever the template', () => {
    const loaded = intentForLoadedRoute(['legacy_precision'], null, 'legacy_precision');
    expect(loaded.guideChosen).toBeNull();
    expect(applyGuideChoice(loaded, 'legacy_anr_corridor').types.sort()).toEqual(['legacy_anr_corridor', 'legacy_precision']);
  });

  it('ignores a persisted guide type that is no longer among the types', () => {
    expect(intentForLoadedRoute(['landing'], 'legacy_precision').guideChosen).toBeNull();
  });

  it('without persisted ownership, keeps a hand-ticked legacy type when the guide changes or is left', () => {
    const loaded = intentForLoadedRoute(['legacy_precision'], undefined, undefined);
    expect(loaded.guideChosen).toBeNull();
    expect(applyGuideChoice(loaded, 'legacy_anr_corridor').types.sort()).toEqual(['legacy_anr_corridor', 'legacy_precision']);
    expect(applyGuideChoice(loaded, null).types).toEqual(['legacy_precision']);
  });

  it('without persisted ownership, still treats a CIMA template\'s subtype as guide-chosen, as before', () => {
    const loaded = intentForLoadedRoute(['circle', 'landing'], undefined, 'circle');
    expect(loaded).toEqual({ types: ['circle', 'landing'], guideChosen: 'circle' });
    expect(applyGuideChoice(loaded, 'duration').types.sort()).toEqual(['duration', 'landing']);
  });

  it('treats the stored template\'s type as the guide-chosen one, so a new task replaces it', () => {
    const loaded = intentForLoadedRoute(['precision', 'landing'], undefined, 'precision');
    expect(loaded).toEqual({ types: ['precision', 'landing'], guideChosen: 'precision' });
    expect(applyGuideChoice(loaded, 'anr').types.sort()).toEqual(['anr', 'landing']);
  });

  it('has no guide choice when there is no stored template or it is not among the types', () => {
    expect(intentForLoadedRoute(['precision'], undefined, null).guideChosen).toBeNull();
    expect(intentForLoadedRoute(['precision'], undefined, undefined).guideChosen).toBeNull();
    expect(intentForLoadedRoute(['precision'], undefined, 'anr').guideChosen).toBeNull();
    expect(intentForLoadedRoute([], undefined, 'anr')).toEqual({ types: [], guideChosen: null });
  });
});
