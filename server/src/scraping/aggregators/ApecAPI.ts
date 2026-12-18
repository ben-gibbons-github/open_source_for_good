// DISABLED (APEC): do not scrape this source. Why: apec.fr terms forbid extracting a substantial part
// of its job offers (EU database right)
// (https://corporate.apec.fr/home/informations-legales-et-conditio.html). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// APEC (apec.fr), France's job board for managers and professionals ("cadres"): ~100k offers. Its search
// page calls a JSON web service (POST /cms/webservices/rechercheOffre) that pages through every offer,
// 100 at a time, newest first, with employer, place, coordinates, pay text and an excerpt. robots.txt
// allows everything. The pages shift daily and are ~100 KB, so they skip the HTTP cache.
const SEARCH_URL = 'https://www.apec.fr/cms/webservices/rechercheOffre';
const OFFER_URL = 'https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/';
const PAGE_SIZE = 100;
const MAX_OFFERS = 200_000;
const REQUEST_DELAY_MS = 300;
const EMIT_EVERY = 2_000;
// Contract type codes APEC's filters use (the rest are rare: work-study, temping, internships).
const CONTRACT_CDD = 101887;

interface ApecOffer {
  numeroOffre?: string;
  intitule?: string;
  nomCommercial?: string;
  lieuTexte?: string;
  salaireTexte?: string;
  texteOffre?: string;
  datePublication?: string;
  latitude?: string;
  longitude?: string;
  offreConfidentielle?: boolean;
  typeContrat?: number;
}

function searchBody(startIndex: number): string {
  return JSON.stringify({
    motsCles: '', lieux: [], fonctions: [], statutPoste: [], typesContrat: [], typesConvention: [], niveauxExperience: [],
    secteursActivite: [], typesTeletravail: [], idNomZonesDeplacement: [], positionNumbersExcluded: [], typeClient: 'CADRE',
    sorts: [{ type: 'DATE', direction: 'DESCENDING' }], pagination: { range: PAGE_SIZE, startIndex }, activeFiltre: true,
    pointGeolocDeReference: { distance: 0 },
  });
}

/** "Douai - 59" -> "Douai (59), France"; "Paris 08 - 75" -> "Paris 08 (75), France". */
export function apecLocation(text: string): string {
  const value = String(text ?? '').trim();
  if (!value) return 'France';
  const match = value.match(/^(.*?)\s+-\s+(\d{2,3}|2A|2B)$/);
  return match ? `${match[1]} (${match[2]}), France` : /france/i.test(value) ? value : `${value}, France`;
}

export function mapApecOffer(offer: ApecOffer): NormalizedPortalJob | null {
  const title = String(offer.intitule ?? '').trim();
  const number = String(offer.numeroOffre ?? '').trim();
  if (!title || !number) return null;
  const postedMs = Date.parse(String(offer.datePublication ?? '').replace(/\+0000$/, 'Z'));
  const lat = Number(offer.latitude);
  const lon = Number(offer.longitude);
  const location = apecLocation(offer.lieuTexte ?? '');
  return {
    title,
    company: offer.offreConfidentielle ? 'Employer not named' : String(offer.nomCommercial ?? '').trim() || 'Employer not named',
    location,
    remote: /t[ée]l[ée]travail|remote/i.test(title) ? 'Remote' : 'Unknown',
    type: offer.typeContrat === CONTRACT_CDD ? 'Temporary' : 'Full-time',
    sourceUrl: `${OFFER_URL}${encodeURIComponent(number)}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: String(offer.texteOffre ?? ''),
    tags: ['APEC'],
    ...postedSalaryFromText(offer.salaireTexte ?? '', location),
    ...(Number.isFinite(lat) && Number.isFinite(lon) && (lat !== 0 || lon !== 0) ? { lat, lon } : {}),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(startIndex: number): Promise<{ offers: ApecOffer[]; total: number }> {
  const response = await scraperFetch(SEARCH_URL, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: searchBody(startIndex),
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, SEARCH_URL, response.statusText);
  const data = await response.json() as { resultats?: ApecOffer[]; totalCount?: number };
  return { offers: data.resultats ?? [], total: Number(data.totalCount ?? 0) };
}

export async function fetchAllApecJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let pending: NormalizedPortalJob[] = [];
  const found: ScrapedJob[] = [];
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates('APEC', pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };
  let total = Infinity;
  let stopped = '';
  const maxOffers = Number(process.env.APEC_MAX_OFFERS) || MAX_OFFERS;
  for (let start = 0; start < Math.min(total, maxOffers); start += PAGE_SIZE) {
    if (isScrapeDeadlineReached()) {
      stopped = 'deadline';
      break;
    }
    let page: { offers: ApecOffer[]; total: number };
    try {
      page = await fetchPage(start);
    } catch (error) {
      if (start === 0) throw error;
      scrapeLog.warn(`[APEC] stopped at offer ${start}: ${String(error)}`);
      stopped = 'request failed';
      break;
    }
    total = page.total;
    if (page.offers.length === 0) break;
    for (const offer of page.offers) {
      const job = mapApecOffer(offer);
      if (job && !byUrl.has(job.sourceUrl)) {
        byUrl.set(job.sourceUrl, job);
        pending.push(job);
      }
    }
    if (pending.length >= EMIT_EVERY) await flush();
    await sleep(REQUEST_DELAY_MS);
  }
  await flush();
  if (stopped) reportScrapeIncomplete(stopped);
  scrapeLog.info(`[APEC] ${found.length} offer(s) of ${Number.isFinite(total) ? total : '?'} listed.`);
  return found;
}
