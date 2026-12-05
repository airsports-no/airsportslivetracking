import { subtypeRepeatsFamily, taskInformationHeading } from './taskInformationNames';

describe('subtypeRepeatsFamily', () => {
  it('is true for the same name, ignoring case and spaces', () => {
    expect(subtypeRepeatsFamily({ family_display_name: 'Poker run', subtype_display_name: ' poker RUN ' })).toBe(true);
  });
  it('is false for a CIMA type with its number', () => {
    expect(subtypeRepeatsFamily({ family_display_name: 'Precision navigation', subtype_display_name: '2.A2 Precision navigation' })).toBe(false);
  });
});

describe('taskInformationHeading', () => {
  it('is empty without task information', () => {
    expect(taskInformationHeading(undefined)).toBe('');
    expect(taskInformationHeading(null)).toBe('');
  });
  it('names only the family when the task type repeats it', () => {
    expect(taskInformationHeading({ family_display_name: 'Landing', subtype_display_name: 'Landing' })).toBe('Landing');
  });
  it('names both when the task type differs', () => {
    expect(taskInformationHeading({ family_display_name: 'Precision navigation', subtype_display_name: '2.A2 Precision navigation' })).toBe(
      'Precision navigation · 2.A2 Precision navigation',
    );
  });
});
