import { describe, expect, it } from 'vitest';
import { apecLocation, mapApecOffer } from './ApecAPI.js';

describe('APEC', () => {
  it('reads places', () => {
    expect(apecLocation('Douai - 59')).toBe('Douai (59), France');
    expect(apecLocation('Paris 08 - 75')).toBe('Paris 08 (75), France');
    expect(apecLocation('Ajaccio - 2A')).toBe('Ajaccio (2A), France');
    expect(apecLocation('')).toBe('France');
  });

  it('maps an offer with pay, coordinates and contract type', () => {
    expect(mapApecOffer({
      numeroOffre: '179497505W', intitule: 'DIRECTEUR.RICE F/H', nomCommercial: 'GIE ALLIANCE GESTION', lieuTexte: 'Les Pavillons-sous-Bois - 93',
      salaireTexte: '50 - 60 k€ brut annuel', texteOffre: "Directeur d'EHPAD", datePublication: '2026-09-28T17:05:12.000+0000',
      latitude: '48.9083172', longitude: '2.5033436', typeContrat: 101887,
    })).toMatchObject({
      title: 'DIRECTEUR.RICE F/H', company: 'GIE ALLIANCE GESTION', location: 'Les Pavillons-sous-Bois (93), France', type: 'Temporary',
      sourceUrl: 'https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/179497505W', posted: '2026-09-28T17:05:12.000Z',
      salaryMin: 50000, salaryMax: 60000, salaryCurrency: 'EUR', salaryPeriod: 'year', lat: 48.9083172, lon: 2.5033436,
    });
    expect(mapApecOffer({ numeroOffre: '1W', intitule: 'Chef de projet', offreConfidentielle: true, nomCommercial: 'X' })?.company).toBe('Employer not named');
  });
});
