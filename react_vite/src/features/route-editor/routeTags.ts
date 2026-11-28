// How a route's task tags are shown: what the author made it for (intended_task_types), and what its content suits
// (compatible_task_types). Pure, so the route card and the list filter share one reading of them.

export interface RouteTagSource {
  intended_task_types?: string[];
  compatible_task_types?: string[];
}

export interface TagSubtype {
  coarse_family: string;
  display_name: string;
  // 'CIMA' for a catalogue type; anything else (or absent) is a legacy type, whose name is its family.
  group?: string;
}

export interface RouteTagGroup {
  // The coarse family: gives the colour, and is what the "also suits" line names.
  family: string;
  // For a made-for chip: the one task type the author chose (its display name). For the "also suits" families: the
  // names of the types of the family the route suits, for the tooltip.
  subtypeNames: string[];
  // The names in this chip that the route does not meet the requirements of yet.
  unmetNames: string[];
}

export interface RouteTags {
  // One entry per task type the author made the route for, named by the type itself (not its family).
  madeFor: RouteTagGroup[];
  // The families of the other types the route's content suits, i.e. not the made-for types themselves, and not a family
  // that a legacy made-for chip already names. Empty when the route has no intent.
  alsoSuitable: RouteTagGroup[];
  // What the route suits when it has no intent (shown as "Suitable for"). Empty when it has one.
  suitable: RouteTagGroup[];
}

export type TaskFilterMode = 'suitable' | 'made_for';

export const unmetRequirementsTooltip = (name: string): string => `This route does not meet the requirements of ${name} yet`;

const groupByFamily = (
  keys: string[],
  subtypeByKey: Record<string, TagSubtype>,
  compatible: Set<string> | null,
): RouteTagGroup[] => {
  const groups = new Map<string, RouteTagGroup>();
  const order: string[] = [];
  for (const key of keys) {
    const subtype = subtypeByKey[key];
    if (!subtype) continue;
    let group = groups.get(subtype.coarse_family);
    if (!group) {
      group = { family: subtype.coarse_family, subtypeNames: [], unmetNames: [] };
      groups.set(subtype.coarse_family, group);
      order.push(subtype.coarse_family);
    }
    group.subtypeNames.push(subtype.display_name);
    if (compatible && !compatible.has(key)) group.unmetNames.push(subtype.display_name);
  }
  return order.map((family) => groups.get(family)!);
};

// [orderedFamilies] is the display order of the families; families outside it follow in first-seen order.
const sortFamilies = (groups: RouteTagGroup[], orderedFamilies: string[]): RouteTagGroup[] => {
  const rank = (family: string) => {
    const index = orderedFamilies.indexOf(family);
    return index === -1 ? orderedFamilies.length : index;
  };
  return groups.map((group, index) => ({ group, index })).sort((a, b) => rank(a.group.family) - rank(b.group.family) || a.index - b.index).map(({ group }) => group);
};

// A CIMA type the viewer may not see ([visibleKeys]) is never shown, whatever the route contains.
export const buildRouteTags = (
  route: RouteTagSource,
  subtypeByKey: Record<string, TagSubtype>,
  visibleKeys: Set<string>,
  orderedFamilies: string[] = [],
): RouteTags => {
  const compatible = (route.compatible_task_types ?? []).filter((key) => visibleKeys.has(key));
  const intended = (route.intended_task_types ?? []).filter((key) => visibleKeys.has(key));
  const compatibleSet = new Set(route.compatible_task_types ?? []);
  if (intended.length === 0) {
    return { madeFor: [], alsoSuitable: [], suitable: sortFamilies(groupByFamily(compatible, subtypeByKey, null), orderedFamilies) };
  }
  // One chip per chosen type: a CIMA type's coarse family is often another family's name (2.A3 is Precision), so
  // naming the family would claim a task the author did not choose.
  const madeFor = sortFamilies(
    intended.flatMap((key) => {
      const subtype = subtypeByKey[key];
      if (!subtype) return [];
      return [{ family: subtype.coarse_family, subtypeNames: [subtype.display_name], unmetNames: compatibleSet.has(key) ? [] : [subtype.display_name] }];
    }),
    orderedFamilies,
  );
  // A legacy type is named like its family, so its family is not "also" suitable merely for that reason. A catalogue
  // type does not name its family, so its family is listed when the route suits another type of it.
  const intendedKeys = new Set(intended);
  const legacyMadeForFamilies = new Set(
    intended.filter((key) => subtypeByKey[key] && subtypeByKey[key].group !== 'CIMA').map((key) => subtypeByKey[key].coarse_family),
  );
  const alsoSuitable = sortFamilies(
    groupByFamily(compatible.filter((key) => !intendedKeys.has(key)), subtypeByKey, null),
    orderedFamilies,
  ).filter((group) => !legacyMadeForFamilies.has(group.family));
  return { madeFor, alsoSuitable, suitable: [] };
};

// The one muted line under the made-for chips: "Also suits Precision, ANR Corridor, Air Sports Race +2" ("Suits ..."
// when the route has no intent). [text] shows at most [maxShown] families; [full] lists them all, for the tooltip.
export const suitsLine = (
  tags: RouteTags,
  familyLabel: (family: string) => string,
  maxShown = 3,
): { text: string; full: string } | null => {
  const groups = tags.madeFor.length > 0 ? tags.alsoSuitable : tags.suitable;
  if (groups.length === 0) return null;
  const prefix = tags.madeFor.length > 0 ? 'Also suits' : 'Suits';
  const labels = groups.map((group) => familyLabel(group.family));
  const shown = labels.slice(0, maxShown).join(', ');
  const rest = labels.length - maxShown;
  return { text: `${prefix} ${shown}${rest > 0 ? ` +${rest}` : ''}`, full: `${prefix} ${labels.join(', ')}` };
};

export const routeMatchesTaskFilter = (route: RouteTagSource, taskTypeKey: string, mode: TaskFilterMode): boolean => {
  if (!taskTypeKey) return true;
  const keys = mode === 'made_for' ? route.intended_task_types : route.compatible_task_types;
  return (keys ?? []).includes(taskTypeKey);
};

// The task types the filter offers: only those in use by at least one route, in the sense of the mode.
export const taskTypeKeysInUse = (routes: RouteTagSource[], mode: TaskFilterMode): Set<string> =>
  new Set(routes.flatMap((route) => (mode === 'made_for' ? route.intended_task_types : route.compatible_task_types) ?? []));

// Routes made for [taskTypeKey] first, otherwise in the order given (a stable sort).
export const routesMadeForFirst = <T extends RouteTagSource>(routes: T[], taskTypeKey: string): T[] => {
  const made = (route: T) => ((route.intended_task_types ?? []).includes(taskTypeKey) ? 0 : 1);
  return routes.map((route, index) => ({ route, index })).sort((a, b) => made(a.route) - made(b.route) || a.index - b.index).map(({ route }) => route);
};

// Which of the list's filter controls to show. A filter by a single type is no help, so with at most one type on offer
// they are hidden, unless one is in use (a filter that is on, or the "made for" mode): then they stay so that the user
// can clear it and switch back.
export const filterControlsShown = (
  optionCount: number,
  mode: TaskFilterMode,
  activeTaskType: string,
): { mode: boolean; taskType: boolean } => ({
  mode: optionCount > 1 || mode !== 'suitable' || activeTaskType !== '',
  taskType: optionCount > 1 || activeTaskType !== '',
});
