// True when the task type's name says the same as its family's, so showing both adds nothing.
export const subtypeRepeatsFamily = (info: { family_display_name: string; subtype_display_name: string }): boolean =>
  (info.family_display_name ?? '').trim().toLowerCase() === (info.subtype_display_name ?? '').trim().toLowerCase();
