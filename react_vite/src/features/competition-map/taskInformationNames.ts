// True when the task type's name says the same as its family's, so showing both adds nothing.
export const subtypeRepeatsFamily = (info: { family_display_name: string; subtype_display_name: string }): boolean =>
  (info.family_display_name ?? '').trim().toLowerCase() === (info.subtype_display_name ?? '').trim().toLowerCase();

// The line under the task name: the family, and the task type unless it only repeats the family. Empty without task information.
export const taskInformationHeading = (
  info: { family_display_name: string; subtype_display_name: string } | null | undefined,
): string => {
  if (!info) return '';
  return subtypeRepeatsFamily(info) ? info.family_display_name : `${info.family_display_name} · ${info.subtype_display_name}`;
};
