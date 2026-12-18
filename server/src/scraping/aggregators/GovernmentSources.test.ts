import { describe, expect, it } from 'vitest';
import { FRANCE_DEPARTEMENTS, mapFranceTravailOffer, parseFranceTravailSalary } from './FranceTravailAPI.js';
import { mapBneOffer, mapBnePartnerOffer } from './ChileBneAPI.js';
import { mapK12Job, parseK12JobIds } from './K12JobSpotAPI.js';

describe('France Travail', () => {
  it('lists every département once', () => {
    expect(FRANCE_DEPARTEMENTS).toHaveLength(101);
    expect(new Set(FRANCE_DEPARTEMENTS).size).toBe(101);
    expect(FRANCE_DEPARTEMENTS).toContain('2A');
    expect(FRANCE_DEPARTEMENTS).not.toContain('20');
  });

  it('reads its pay labels', () => {
    expect(parseFranceTravailSalary('Mensuel de 1800.00 Euros à 2000.00 Euros sur 12 mois')).toEqual({ min: 1800, max: 2000, currency: 'EUR', period: 'month' });
    expect(parseFranceTravailSalary('Horaire de 11.88 Euros sur 12 mois')).toEqual({ min: 11.88, max: 11.88, currency: 'EUR', period: 'hour' });
    expect(parseFranceTravailSalary('Annuel de 35000.00 Euros à 42000.00 Euros')).toEqual({ min: 35000, max: 42000, currency: 'EUR', period: 'year' });
    expect(parseFranceTravailSalary('Selon profil')).toBeNull();
  });

  it('maps an offer', () => {
    const job = mapFranceTravailOffer({
      id: '198ABCD', intitule: 'Aide-soignant / Aide-soignante (H/F)', description: 'Vous assurez les soins.', dateCreation: '2026-09-25T10:00:00.000Z',
      lieuTravail: { libelle: '69 - LYON 03', latitude: 45.76, longitude: 4.85 }, entreprise: { nom: 'Clinique du Parc' },
      typeContrat: 'CDI', typeContratLibelle: 'Contrat à durée indéterminée', experienceExige: 'D', experienceLibelle: 'Débutant accepté',
      competences: [{ libelle: 'Réaliser des soins d’hygiène' }], salaire: { libelle: 'Mensuel de 1900.00 Euros sur 12 mois' },
      dureeTravailLibelleConverti: 'Temps plein', secteurActiviteLibelle: 'Activités hospitalières', trancheEffectifEtab: '100 à 199 salariés',
    });
    expect(job).toMatchObject({
      title: 'Aide-soignant / Aide-soignante (H/F)', company: 'Clinique du Parc', location: 'LYON 03, France', type: 'Full-time',
      sourceUrl: 'https://candidat.francetravail.fr/offres/recherche/detail/198ABCD', salaryMin: 1900, salaryPeriod: 'month', salarySource: 'posted', lat: 45.76,
    });
    expect(job?.meta).toEqual(expect.arrayContaining([
      ['seniority', 'entry'], ['contract_type', 'Contrat à durée indéterminée'], ['industry', 'Activités hospitalières'],
      ['org_size', '100 à 199 salariés'], ['skill', 'Réaliser des soins d’hygiène'],
    ]));
  });
});

describe('Chile BNE', () => {
  it('maps its own offers', () => {
    expect(mapBneOffer({ codigo: '2026-114877', fecha: '27/09/26', titulo: 'Psic&oacute;logo/a', empresa: 'MED CENTRAL SPA', region: 'Bío Bío', comuna: 'Santa Juana' }))
      .toMatchObject({ title: 'Psicólogo/a', company: 'MED CENTRAL SPA', location: 'Santa Juana, Bío Bío, Chile', sourceUrl: 'https://www.bne.cl/oferta/2026-114877', posted: '2026-09-27' });
  });

  it("keeps the public sector's carried offers, with pay, and drops private job boards' ones", () => {
    const offer = {
      id: '8829323', puesto: 'Administrador/a de Contrato', nombreEmpresaVacante: 'Servicio de Salud Metropolitano', direccion: 'Chile, R.Metropolitana, Santiago Centro',
      salMin: '687000', salMax: '707000', tipoContrato: 'Contrata', experiencia: 'Menos de 1 año', fecIniPublicacion: '27/09/26 12:00',
      url: 'https://www.empleospublicos.cl/pub/convocatorias/avisoconvocatoria.aspx?i=137', publicador: 'Empleos Públicos',
    };
    const job = mapBnePartnerOffer(offer);
    expect(job).toMatchObject({
      company: 'Servicio de Salud Metropolitano', location: 'Santiago Centro, R.Metropolitana, Chile', sourceUrl: 'https://www.bne.cl/ofertaEmpleoPublico/8829323',
      salaryMin: 687000, salaryMax: 707000, salaryCurrency: 'CLP', salaryPeriod: 'month', posted: '2026-09-27',
    });
    expect(job?.meta).toEqual(expect.arrayContaining([['contract_type', 'Contrata'], ['sector', 'government']]));
    expect(mapBnePartnerOffer({ ...offer, url: 'https://eurofirms.pandape.computrabajo.com/Detail/13737614', publicador: 'SherlockHR' })).toBeNull();
  });
});

describe('K12JobSpot', () => {
  const posting = {
    id: 209277, title: 'District Paraprofessional', postedDate: '2026-08-05T00:00:00-06:00', hiringOrganization: 'Park County School District RE 2',
    location: { city: 'Fairplay', regionCode: 'CO', isRemote: false }, jobLocation: [{ city: 'Fairplay', regionCode: 'CO' }], types: ['Full-time'],
    positionAreas: ['Instructional Support'], gradeLevels: ['1st', '2nd'], paragraphs: [{ content: '<p>Work in the classroom.</p>' }],
  };

  it('reads job ids from sitemaps', () => {
    expect(parseK12JobIds('<url><loc>https://www.k12jobspot.com/Job/107489</loc></url><url><loc>https://www.k12jobspot.com/Job/5</loc></url>')).toEqual([107489, 5]);
  });

  it('maps a posting', () => {
    expect(mapK12Job(posting, Date.parse('2026-09-27'))).toMatchObject({
      title: 'District Paraprofessional', company: 'Park County School District RE 2', location: 'Fairplay, CO, United States', type: 'Full-time',
      sourceUrl: 'https://www.k12jobspot.com/Job/209277', description: 'Work in the classroom.',
      meta: [['sector', 'education'], ['category', 'Instructional Support'], ['grade_level', '1st'], ['grade_level', '2nd'], ['employment_type', 'Full-time']],
    });
  });

  it('skips postings older than two years', () => {
    expect(mapK12Job({ ...posting, postedDate: '2017-01-01' }, Date.parse('2026-09-27'))).toBeNull();
  });
});
