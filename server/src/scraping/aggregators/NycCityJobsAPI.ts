import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { schemaOrgMeta } from '../core/SchemaOrgJobPosting.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// The City of New York's own jobs site (cityjobs.nyc.gov). Its robots.txt allows the job pages and its
// sitemap lists every open vacancy with the date it last changed; each job page carries JobPosting
// structured data, and names the hiring agency. Pages are read one at a time, a second apart, and a page
// is fetched again only when its sitemap date changes (the date keys the cached copy).

const COMPONENT = 'NYCCityJobs';
const SITEMAP_URL = 'https://cityjobs.nyc.gov/vacanciessitemap.xml';
const REQUEST_DELAY_MS = 1_000;
const EMIT_EVERY = 100;

interface SitemapEntry {
  url: string;
  lastmod: string;
}

type JobPosting = Record<string, unknown> & {
  title?: string;
  url?: string;
  description?: string;
  datePosted?: string;
  employmentType?: string | string[];
  jobBenefits?: string;
  jobLocation?: Array<{ address?: { addressLocality?: string } }> | { address?: { addressLocality?: string } };
};

export function parseNycSitemap(xml: string): SitemapEntry[] {
  return Array.from(xml.matchAll(/<loc>(https:\/\/cityjobs\.nyc\.gov\/job\/[^<]+)<\/loc>\s*<lastmod>([^<]+)<\/lastmod>/g), (match) => ({ url: match[1], lastmod: match[2] }));
}

/** The JobPosting in a page's JSON-LD, or null. */
export function extractJobPosting(html: string): JobPosting | null {
  for (const match of html.matchAll(/<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)) {
    try {
      const data = JSON.parse(match[1]) as JobPosting | JobPosting[];
      const posting = (Array.isArray(data) ? data : [data]).find((node) => node?.['@type'] === 'JobPosting');
      if (posting) return posting;
    } catch {
      // Not JSON: skip it.
    }
  }
  return null;
}

const SMALL_WORDS = new Set(['of', 'and', 'the', 'for', 'on', 'in', '&']);
// City agency initials, kept in capitals.
const ACRONYMS = new Set(['hra', 'nypd', 'fdny', 'doe', 'dohmh', 'dep', 'dot', 'hpd', 'dcas', 'dsny', 'doc', 'dob', 'dpr', 'dycd', 'cuny',
  'oem', 'doi', 'dof', 'dcp', 'dhs', 'acs', 'tlc', 'omb', 'doitt', 'nycha', 'mocj', 'dcwp', 'nyc', 'it', 'ccrb', 'dfta', 'sbs', 'edc', 'ddc']);

function decodeEntities(value: string): string {
  return value.replace(/&#x([0-9a-f]+);/gi, (_, code: string) => String.fromCodePoint(parseInt(code, 16)))
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, '&');
}

function titleCase(value: string): string {
  return value.toLowerCase().split(/\s+/).filter(Boolean)
    .map((word, index) => word.split('/').map((part) => {
      if (ACRONYMS.has(part)) return part.toUpperCase();
      if (index > 0 && SMALL_WORDS.has(part)) return part;
      return part.replace(/^[a-z]/, (letter) => letter.toUpperCase());
    }).join('/'))
    .join(' ');
}

/** The page's agency ("<label class="Agency">Agency:</label> DEPT OF YOUTH &amp; COMM DEV SRVS") -> "Dept of Youth & Comm Dev Srvs". */
export function nycAgency(html: string): string {
  const raw = html.match(/class="Agency"[^>]*>\s*Agency:\s*<\/label>\s*([^<]+?)\s*</)?.[1] ?? '';
  return titleCase(decodeEntities(raw).replace(/\s+/g, ' ').trim());
}

/** "MANHATTAN" -> "Manhattan, New York, NY"; "NYC ALL BOROS" -> "New York, NY". */
export function nycLocation(locality: string): string {
  const place = locality.trim();
  if (!place || /all boros|nyc|new york/i.test(place)) return 'New York, NY, United States';
  return `${titleCase(place)}, New York, NY, United States`;
}

export function mapNycPosting(url: string, posting: JobPosting, agency: string): NormalizedPortalJob | null {
  const title = String(posting.title ?? '').trim();
  if (!title) return null;
  const locations = Array.isArray(posting.jobLocation) ? posting.jobLocation : posting.jobLocation ? [posting.jobLocation] : [];
  const location = nycLocation(String(locations[0]?.address?.addressLocality ?? ''));
  const type = String((Array.isArray(posting.employmentType) ? posting.employmentType[0] : posting.employmentType) ?? '');
  const postedMs = Date.parse(String(posting.datePosted ?? ''));
  return {
    title,
    company: agency ? `NYC ${agency}` : 'City of New York',
    location,
    remote: 'Unknown',
    type: /part/i.test(type) ? 'Part-time' : 'Full-time',
    sourceUrl: String(posting.url ?? url),
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: String(posting.description ?? ''),
    tags: ['NYC Jobs', 'Government'],
    // The pay range is given as the posting's "benefits": "$62,868.00 – $72,298.00".
    ...postedSalaryFromText(posting.jobBenefits, location),
    meta: [...schemaOrgMeta(posting), ...(agency ? [['Agency', agency] as [string, string]] : [])],
  };
}

async function getText(url: string, cacheScope?: string): Promise<{ status: number; text: string }> {
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html,application/xml' } }, cacheScope ? { cacheScope } : {});
  return { status: response.status, text: response.ok ? await response.text() : '' };
}

export async function fetchAllNycCityJobs(): Promise<ScrapedJob[]> {
  const sitemap = await getText(SITEMAP_URL, `sitemap-${new Date().toISOString().slice(0, 13)}`);
  if (sitemap.status !== 200) throw new HttpStatusError(sitemap.status, SITEMAP_URL, 'sitemap');
  const entries = parseNycSitemap(sitemap.text);
  const found: ScrapedJob[] = [];
  let pending: NormalizedPortalJob[] = [];
  let failed = 0;
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates(COMPONENT, pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };
  for (const entry of entries) {
    if (isScrapeDeadlineReached()) break;
    try {
      // Keyed to the sitemap date, so an unchanged posting is replayed from the cache.
      const page = await getText(entry.url, entry.lastmod);
      const posting = page.status === 200 ? extractJobPosting(page.text) : null;
      const job = posting ? mapNycPosting(entry.url, posting, nycAgency(page.text)) : null;
      if (job) pending.push(job);
    } catch (error) {
      failed += 1;
      if (failed <= 5) scrapeLog.warn(`[NYCCityJobs] ${entry.url}: ${String(error)}`);
    }
    if (pending.length >= EMIT_EVERY) await flush();
    await new Promise((resolve) => setTimeout(resolve, REQUEST_DELAY_MS));
  }
  await flush();
  scrapeLog.info(`[NYCCityJobs] ${found.length} jobs from ${entries.length} sitemap entries (${failed} failed).`);
  return found;
}
