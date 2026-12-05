import { subtypeRepeatsFamily } from './taskInformationNames';

describe('subtypeRepeatsFamily', () => {
  it('is true for the same name, ignoring case and spaces', () => {
    expect(subtypeRepeatsFamily({ family_display_name: 'Poker run', subtype_display_name: ' poker RUN ' })).toBe(true);
  });
  it('is false for a CIMA type with its number', () => {
    expect(subtypeRepeatsFamily({ family_display_name: 'Precision navigation', subtype_display_name: '2.A2 Precision navigation' })).toBe(false);
  });
});
