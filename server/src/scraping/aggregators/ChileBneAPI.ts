import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { salaryFromRange } from '../core/SalaryText.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// Chile's Bolsa Nacional de Empleo (bne.cl, Ministry of Labour). Its search pages load JSON: the
// BNE's own offers (~8.5k, 100 per page) and offers it carries from partner portals and the public
// sector (500 per page) with employer, pay, contract, schedule and requirements. Of the carried offers
// we keep the public sector's (empleospublicos.cl) only: the partner portals are private job boards
// that haven't given us permission to republish their listings (ScrapingPolicy.md).
const BASE_URL = 'https://www.bne.cl';
const OWN_PAGE_SIZE = 100;
const PARTNER_PAGE_SIZE = 500;
const REQUEST_DELAY_MS = 300;
const MAX_PAGES = 400;

interface BneOffer {
  codigo?: string | number;
  fecha?: string;
  titulo?: string;
  descripcion?: string;
  empresa?: string;
  mostrarEmpresa?: boolean;
  region?: string;
  comuna?: string;
  aceptarDiscapacidad?: boolean;
}

interface BnePartnerOffer {
  id?: string | number;
  puesto?: string;
  descripcion?: string;
  ocupacion?: string;
  titulacion?: string;
  experiencia?: string;
  direccion?: string;
  salMin?: string | number;
  salMax?: string | number;
  tipoContrato?: string;
  nombreEmpresaVacante?: string;
  industria?: string;
  url?: string;
  horasLaborales?: string;
  fecIniPublicacion?: string;
  publicador?: string;
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', aacute: 'á', eacute: 'é', iacute: 'í', oacute: 'ó', uacute: 'ú', ntilde: 'ñ', Aacute: 'Á', Eacute: 'É', Iacute: 'Í', Oacute: 'Ó', Uacute: 'Ú', Ntilde: 'Ñ', uuml: 'ü', ordm: 'º', ordf: 'ª' };

function decode(value: unknown): string {
  return String(value ?? '')
    .replace(/&#(\d+);/g, (_match, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&([a-zA-Z]+);/g, (match, name: string) => ENTITIES[name] ?? match)
    .trim();
}

/** "27/09/26" or "27/09/26 12:00" -> ISO date. */
function parseDate(value: string | undefined): string | undefined {
  const match = String(value ?? '').match(/^(\d{1,2})\/(\d{1,2})\/(\d{2,4})/);
  if (!match) return undefined;
  const year = match[3].length === 2 ? `20${match[3]}` : match[3];
  return `${year}-${match[2].padStart(2, '0')}-${match[1].padStart(2, '0')}`;
}

export function mapBneOffer(offer: BneOffer): NormalizedPortalJob | null {
  const title = decode(offer.titulo);
  if (!offer.codigo || !title) return null;
  const place = [decode(offer.comuna), decode(offer.region), 'Chile'].filter(Boolean).join(', ');
  return {
    title,
    company: (offer.mostrarEmpresa !== false && decode(offer.empresa)) || UNNAMED_EMPLOYER,
    location: place,
    remote: 'Unknown',
    type: 'Full-time',
    sourceUrl: `${BASE_URL}/oferta/${encodeURIComponent(String(offer.codigo))}`,
    posted: parseDate(offer.fecha),
    description: sanitizeJobDescription(decode(offer.descripcion)),
    tags: ['ChileBNE', 'CL'],
    meta: offer.aceptarDiscapacidad ? ['open to disabled workers'] : [],
  };
}

/** "Chile, R.Metropolitana, Santiago Centro" -> "Santiago Centro, R.Metropolitana, Chile". */
function partnerLocation(value: string | undefined): string {
  const parts = decode(value).split(',').map((part) => part.trim()).filter(Boolean);
  const [country, ...rest] = parts;
  if (!country) return 'Chile';
  return /^chile$/i.test(country) ? [...rest.reverse(), 'Chile'].join(', ') : parts.join(', ');
}

export function mapBnePartnerOffer(offer: BnePartnerOffer): NormalizedPortalJob | null {
  const title = decode(offer.puesto);
  if (!offer.id || !title) return null;
  const isPublic = /empleospublicos/i.test(String(offer.url ?? ''));
  if (!isPublic) return null;
  const hours = decode(offer.horasLaborales);
  return {
    title,
    company: decode(offer.nombreEmpresaVacante) || UNNAMED_EMPLOYER,
    location: partnerLocation(offer.direccion),
    remote: /teletrabajo|remoto/i.test(`${title} ${hours}`) ? 'Remote' : 'Unknown',
    type: /part[\s-]?time|media jornada|jornada parcial/i.test(hours) ? 'Part-time' : 'Full-time',
    sourceUrl: `${BASE_URL}/ofertaEmpleoPublico/${encodeURIComponent(String(offer.id))}`,
    posted: parseDate(offer.fecIniPublicacion),
    description: sanitizeJobDescription(decode(offer.descripcion)),
    // Chilean pay is stated per month, in pesos.
    ...postedSalary(salaryFromRange(offer.salMin, offer.salMax, 'CLP', 'month')),
    tags: ['ChileBNE', 'CL'],
    meta: [
      ...metaPairs('experience_required', decode(offer.experiencia)),
      ...metaPairs('education', decode(offer.titulacion)),
      ...metaPairs('occupation', decode(offer.ocupacion)),
      ...metaPairs('industry', decode(offer.industria)),
      ...metaPairs('contract_type', decode(offer.tipoContrato)),
      ...metaPairs('schedule', hours),
      ...metaPairs('via', decode(offer.publicador)),
      ['sector', 'government'] as [string, string],
    ],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchJson<T>(path: string, params: Record<string, string>): Promise<T> {
  const url = `${process.env.CHILE_BNE_URL || BASE_URL}${path}?${new URLSearchParams(params)}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(90_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`BNE returned ${response.status} ${response.statusText} for ${path}`);
  const data = await response.json() as T;
  if (!response.fromCache) await sleep(Number(process.env.CHILE_BNE_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
  return data;
}

export async function fetchAllChileBneJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  const keep = async (jobs: NormalizedPortalJob[], query: string, page: number) => {
    const fresh = jobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({ sourceName: 'ChileBNE', query, page, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('ChileBNE', fresh));
  };

  const crawl = async <T>(label: string, fetchPage: (page: number) => Promise<{ offers: T[]; pages: number }>, map: (offer: T) => NormalizedPortalJob | null) => {
    let pages = 1;
    for (let page = 1; page <= Math.min(pages, MAX_PAGES) && !stopReason; page += 1) {
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        break;
      }
      try {
        const result = await fetchPage(page);
        pages = result.pages;
        if (result.offers.length === 0) break;
        await keep(result.offers.map(map).filter((job): job is NormalizedPortalJob => job !== null), label, page);
      } catch (error) {
        if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
        else scrapeLog.warn(`[ChileBNE] ${label} page ${page} failed: ${String(error)}`);
        break;
      }
    }
  };

  await crawl<BneOffer>('bne', async (page) => {
    const data = await fetchJson<{ paginaOfertas?: { resultados?: BneOffer[]; numPaginasTotal?: number } }>('/data/ofertas/buscarListas', {
      mostrar: 'empleo', numPaginaRecuperar: String(page), numResultadosPorPagina: String(OWN_PAGE_SIZE), clasificarYPaginar: 'true',
    });
    return { offers: data.paginaOfertas?.resultados ?? [], pages: Number(data.paginaOfertas?.numPaginasTotal ?? 1) };
  }, mapBneOffer);

  await crawl<BnePartnerOffer>('partners', async (page) => {
    const data = await fetchJson<{ resultados?: BnePartnerOffer[]; numPaginasTotal?: number }>('/data/ofertasEmpleoExterno/buscar', {
      mostrar: 'empleo-externo', numPaginaRecuperar: String(page), numResultadosPorPagina: String(PARTNER_PAGE_SIZE),
    });
    return { offers: data.resultados ?? [], pages: Number(data.numPaginasTotal ?? 1) };
  }, mapBnePartnerOffer);

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[ChileBNE] ${byUrl.size} offer(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('ChileBNE', Array.from(byUrl.values()));
}
