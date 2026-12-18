import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { salaryFromRange, type SalaryPeriod } from '../core/SalaryText.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// France Travail (formerly Pôle emploi), France's public employment service: the "Offres d'emploi v2"
// API of francetravail.io. It needs an app registered there (FRANCE_TRAVAIL_CLIENT_ID and
// FRANCE_TRAVAIL_CLIENT_SECRET); without one the scraper does nothing. A search returns 150 offers per
// request and at most 3,150 per query (the range can't start past 3,000), so a run asks for each
// département and splits one with more offers into creation-date windows.
const TOKEN_URL = 'https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire';
const SEARCH_URL = 'https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search';
const JOB_URL = 'https://candidat.francetravail.fr/offres/recherche/detail/';
const SCOPE = 'api_offresdemploiv2 o2dsoffre';
const PAGE_SIZE = 150;
const QUERY_CAP = 3_150;
const REQUEST_DELAY_MS = 250;
// Offers stay listed for a few weeks; older windows add little.
const LOOKBACK_DAYS = 45;
const DAY_MS = 24 * 60 * 60 * 1000;

export const FRANCE_DEPARTEMENTS = [
  ...Array.from({ length: 95 }, (_, index) => String(index + 1).padStart(2, '0')).filter((code) => code !== '20'),
  '2A', '2B', '971', '972', '973', '974', '976',
];

interface FranceTravailOffer {
  id?: string;
  intitule?: string;
  description?: string;
  dateCreation?: string;
  lieuTravail?: { libelle?: string; latitude?: number; longitude?: number; codePostal?: string };
  romeLibelle?: string;
  appellationlibelle?: string;
  entreprise?: { nom?: string | null; entrepriseAdaptee?: boolean };
  typeContrat?: string;
  typeContratLibelle?: string;
  natureContrat?: string;
  experienceExige?: string;
  experienceLibelle?: string;
  formations?: Array<{ niveauLibelle?: string; domaineLibelle?: string }>;
  langues?: Array<{ libelle?: string }>;
  permis?: Array<{ libelle?: string }>;
  competences?: Array<{ libelle?: string }>;
  qualitesProfessionnelles?: Array<{ libelle?: string }>;
  salaire?: { libelle?: string; commentaire?: string };
  dureeTravailLibelleConverti?: string;
  alternance?: boolean;
  nombrePostes?: number;
  accessibleTH?: boolean;
  qualificationLibelle?: string;
  secteurActiviteLibelle?: string;
  trancheEffectifEtab?: string;
  origineOffre?: { urlOrigine?: string };
}

interface SearchResponse { resultats?: FranceTravailOffer[] }

const SALARY_PERIODS: Record<string, SalaryPeriod> = { horaire: 'hour', journalier: 'day', hebdomadaire: 'week', mensuel: 'month', annuel: 'year' };

/** "Mensuel de 1800.00 Euros à 2000.00 Euros sur 12 mois" -> 1800-2000 EUR a month. */
export function parseFranceTravailSalary(label: string | undefined) {
  const match = String(label ?? '').match(/^(Horaire|Journalier|Hebdomadaire|Mensuel|Annuel)\s+de\s+([\d.]+)\s+Euros(?:\s+à\s+([\d.]+)\s+Euros)?/i);
  if (!match) return null;
  return salaryFromRange(match[2], match[3] ?? match[2], 'EUR', SALARY_PERIODS[match[1].toLowerCase()]);
}

/** "75 - Paris 15e Arrondissement" -> "Paris 15e Arrondissement, France". */
function formatLocation(label: string | undefined): string {
  const place = String(label ?? '').replace(/^\s*[\dAB]{2,3}\s*-\s*/, '').trim();
  return place ? `${place}, France` : 'France';
}

function offerMeta(offer: FranceTravailOffer): JobMetaTag[] {
  const years = String(offer.experienceLibelle ?? '').match(/(\d+)\s*An/i)?.[1];
  const months = String(offer.experienceLibelle ?? '').match(/(\d+)\s*Mois/i)?.[1];
  const openings = Number(offer.nombrePostes);
  return [
    ...(offer.experienceExige === 'D' ? metaPairs('seniority', 'entry') : []),
    ...metaPairs('experience_years', years ? `${years}+` : months ? `${Math.max(0, Math.round(Number(months) / 12))}+` : ''),
    ...metaPairs('experience_level', offer.experienceLibelle ?? ''),
    ...metaPairs('contract_type', offer.typeContratLibelle ?? offer.typeContrat ?? ''),
    ...metaPairs('employment_type', offer.dureeTravailLibelleConverti ?? ''),
    ...metaPairs('industry', offer.secteurActiviteLibelle ?? ''),
    ...metaPairs('org_size', offer.trancheEffectifEtab ?? ''),
    ...metaPairs('occupation', offer.appellationlibelle ?? offer.romeLibelle ?? ''),
    ...metaPairs('qualification', offer.qualificationLibelle ?? ''),
    ...metaPairs('education', (offer.formations ?? []).map((formation) => [formation.niveauLibelle, formation.domaineLibelle].filter(Boolean).join(' - '))),
    ...metaPairs('skill', (offer.competences ?? []).map((skill) => skill.libelle ?? '').slice(0, 20)),
    ...metaPairs('soft_skill', (offer.qualitesProfessionnelles ?? []).map((quality) => quality.libelle ?? '')),
    ...metaPairs('language', (offer.langues ?? []).map((language) => language.libelle ?? '')),
    ...metaPairs('driving_license', (offer.permis ?? []).map((permit) => permit.libelle ?? '')),
    ...metaPairs('pay_details', offer.salaire?.commentaire ?? ''),
    ...(Number.isFinite(openings) && openings > 1 ? metaPairs('openings', String(openings)) : []),
    ...(offer.alternance ? ['work-study (alternance)'] : []),
    ...(offer.accessibleTH ? ['open to disabled workers'] : []),
  ];
}

export function mapFranceTravailOffer(offer: FranceTravailOffer): NormalizedPortalJob | null {
  const title = String(offer.intitule ?? '').trim();
  if (!offer.id || !title) return null;
  const lat = Number(offer.lieuTravail?.latitude);
  const lon = Number(offer.lieuTravail?.longitude);
  const hours = String(offer.dureeTravailLibelleConverti ?? '');
  return {
    title,
    company: String(offer.entreprise?.nom ?? '').trim() || UNNAMED_EMPLOYER,
    location: formatLocation(offer.lieuTravail?.libelle),
    remote: /télétravail|teletravail|remote/i.test(`${title} ${offer.description ?? ''}`) ? 'Hybrid' : 'Unknown',
    type: /partiel/i.test(hours) ? 'Part-time' : offer.typeContrat === 'CDD' || offer.typeContrat === 'MIS' || offer.typeContrat === 'SAI' ? 'Temporary' : 'Full-time',
    sourceUrl: `${JOB_URL}${encodeURIComponent(offer.id)}`,
    posted: offer.dateCreation,
    description: sanitizeJobDescription(offer.description ?? ''),
    ...postedSalary(parseFranceTravailSalary(offer.salaire?.libelle)),
    tags: ['FranceTravail', 'FR', ...(offer.romeLibelle ? [offer.romeLibelle] : [])],
    meta: offerMeta(offer),
    lat: Number.isFinite(lat) && lat !== 0 ? lat : undefined,
    lon: Number.isFinite(lon) && lon !== 0 ? lon : undefined,
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

interface Token { value: string; expiresAtMs: number }

/** The token endpoint refused our credentials (400/401/403): every query would be refused the same way. */
class TokenRefusedError extends Error {}

async function fetchToken(clientId: string, clientSecret: string): Promise<Token> {
  // Tokens are never cached: noStore.
  const response = await scraperFetch(TOKEN_URL, {
    method: 'POST',
    signal: AbortSignal.timeout(30_000),
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ grant_type: 'client_credentials', client_id: clientId, client_secret: clientSecret, scope: SCOPE }).toString(),
  }, { noStore: true });
  const message = `France Travail token request returned ${response.status} ${response.statusText}`;
  if ([400, 401, 403].includes(response.status)) throw new TokenRefusedError(message);
  if (!response.ok) throw new Error(message);
  const data = await response.json() as { access_token?: string; expires_in?: number };
  if (!data.access_token) throw new Error('France Travail token response had no access_token');
  return { value: data.access_token, expiresAtMs: Date.now() + Math.max(60, Number(data.expires_in ?? 1499) - 60) * 1000 };
}

/** The total a search reports: Content-Range "offres 0-149/12345". */
function totalFrom(contentRange: string | null): number {
  return Number(contentRange?.match(/\/(\d+)\s*$/)?.[1] ?? 0);
}

export async function fetchAllFranceTravailJobs(): Promise<ScrapedJob[]> {
  const clientId = String(process.env.FRANCE_TRAVAIL_CLIENT_ID ?? '').trim();
  const clientSecret = String(process.env.FRANCE_TRAVAIL_CLIENT_SECRET ?? '').trim();
  if (!clientId || !clientSecret) {
    scrapeLog.info('[FranceTravail] FRANCE_TRAVAIL_CLIENT_ID / FRANCE_TRAVAIL_CLIENT_SECRET not set; skipping (see ScraperTodo.md).');
    return [];
  }
  let token: Token | null = null;
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let requests = 0;

  const search = async (params: Record<string, string>, start: number): Promise<{ offers: FranceTravailOffer[]; total: number } | null> => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      if (!token || Date.now() >= token.expiresAtMs) token = await fetchToken(clientId, clientSecret);
      const url = `${SEARCH_URL}?${new URLSearchParams({ ...params, range: `${start}-${start + PAGE_SIZE - 1}` })}`;
      requests += 1;
      const response = await scraperFetch(url, {
        method: 'GET',
        signal: AbortSignal.timeout(60_000),
        headers: { Authorization: `Bearer ${token.value}`, Accept: 'application/json' },
      }, { cacheScope: cacheScopeForDays(1) });
      // 204: nothing matches.
      if (response.status === 204) return { offers: [], total: 0 };
      if (!response.ok) throw new Error(`France Travail search returned ${response.status} ${response.statusText}`);
      const data = await response.json() as SearchResponse;
      if (!response.fromCache) await sleep(Number(process.env.FRANCE_TRAVAIL_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
      return { offers: data.resultats ?? [], total: totalFrom(response.headers.get('content-range')) };
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      // Refused credentials end the run at the first query, not one token request per département (2026-10-06: about 100 a run).
      else if (error instanceof TokenRefusedError) {
        stopReason = 'token refused';
        scrapeLog.warn(`[FranceTravail] ${error.message}: the credentials are refused; stopping this run.`);
      } else scrapeLog.warn(`[FranceTravail] Failed ${JSON.stringify(params)} @${start}: ${String(error)}`);
      return null;
    }
  };

  const keep = async (offers: FranceTravailOffer[], query: string, page: number) => {
    const mapped = offers.map(mapFranceTravailOffer).filter((job): job is NormalizedPortalJob => job !== null);
    const fresh = mapped.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of mapped) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({ sourceName: 'FranceTravail', query, page, jobsFound: mapped.length, sourceUrls: mapped.map((job) => job.sourceUrl) });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('FranceTravail', fresh));
  };

  /** Every offer of one query, paging up to the API's cap; returns the reported total. */
  const crawl = async (params: Record<string, string>): Promise<number | null> => {
    const first = await search(params, 0);
    if (!first) return null;
    const query = new URLSearchParams(params).toString();
    await keep(first.offers, query, 1);
    if (first.total > QUERY_CAP) return first.total;
    for (let start = PAGE_SIZE, page = 2; start < first.total && !stopReason; start += PAGE_SIZE, page += 1) {
      const next = await search(params, start);
      if (!next || next.offers.length === 0) break;
      await keep(next.offers, query, page);
    }
    return first.total;
  };

  const isoDay = (ms: number) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const today = Math.floor(Date.now() / DAY_MS) * DAY_MS;
  for (const departement of FRANCE_DEPARTEMENTS) {
    if (stopReason) break;
    const total = await crawl({ departement });
    if (total === null || total <= QUERY_CAP) continue;
    // Too many for one query: one creation-date window at a time, a week then a day.
    for (let end = today + DAY_MS; end > today - LOOKBACK_DAYS * DAY_MS && !stopReason; end -= 7 * DAY_MS) {
      const weekTotal = await crawl({ departement, minCreationDate: isoDay(end - 7 * DAY_MS), maxCreationDate: isoDay(end) });
      if (weekTotal === null || weekTotal <= QUERY_CAP) continue;
      for (let dayEnd = end; dayEnd > end - 7 * DAY_MS && !stopReason; dayEnd -= DAY_MS) {
        await crawl({ departement, minCreationDate: isoDay(dayEnd - DAY_MS), maxCreationDate: isoDay(dayEnd) });
      }
    }
  }

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[FranceTravail] ${byUrl.size} offer(s) from ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('FranceTravail', Array.from(byUrl.values()));
}
