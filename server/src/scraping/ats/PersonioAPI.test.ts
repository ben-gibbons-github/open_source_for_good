import { describe, expect, it } from 'vitest';
import { isLegalFormOnly, personioPageCompany } from './PersonioAPI.js';

describe('Personio company names', () => {
  it('spots a subcompany that is only a legal form', () => {
    for (const name of ['GmbH', 'Inc.', 'SRL', 'e.V.', 'GmbH & Co. KG', 'Ltd', 'S.A.', 'B.V.', 'AG']) expect(isLegalFormOnly(name), name).toBe(true);
    for (const name of ['VMRay GmbH', 'Hagos eG', 'AGCO', 'Seeburger AG', 'Inca']) expect(isLegalFormOnly(name), name).toBe(false);
  });

  it("reads the company from the board page's title", () => {
    expect(personioPageCompany('<title>Jobs at ACCURE</title>')).toBe('ACCURE');
    expect(personioPageCompany('<title>Jobs bei Deutsche Gesellschaft für Nachhaltiges Bauen - DGNB e.V.</title>')).toBe('Deutsche Gesellschaft für Nachhaltiges Bauen - DGNB e.V.');
    expect(personioPageCompany('<title>Jobs at Smith &amp; Sons GmbH</title>')).toBe('Smith & Sons GmbH');
    expect(personioPageCompany('<title>Personio</title>')).toBe('');
  });
});
