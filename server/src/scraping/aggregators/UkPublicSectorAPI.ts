import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { schemaOrgMeta, schemaOrgSalary } from '../core/SchemaOrgJobPosting.js';
import { normalizeJobsWithCoordinates, postedSalary, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { SITE_REFERER } from '../core/httpCache/ScraperIdentity.js';

// Two UK public-sector boards:
// - NHS Jobs (jobs.nhs.uk), the NHS's own board in England and Wales: ~12,500 postings from
//   trusts and GP practices. Its search pages list 10 postings each with employer, place, salary,
//   dates, contract type and working pattern (no description, which would take a page per posting).
//   DISABLED: its terms allow extracts for personal, non-commercial use only; republishing needs its
//   prior written agreement (NHSJobs in BLOCKED_SOURCES, core/SourceCompliance.ts; ScrapingPolicy.md).
// - Teaching Vacancies (teaching-vacancies.service.gov.uk), the Department for Education's free
//   board for schools in England: ~7,000 postings, 100 per page from its public API as schema.org
//   JobPosting records with full descriptions. Its listings are published under the Open Government
//   Licence, and the API gives a job's source data only to requests that name a referrer.
const NHS_SEARCH_URL = 'https://www.jobs.nhs.uk/candidate/search/results';
const NHS_JOB_URL = 'https://www.jobs.nhs.uk/candidate/jobadvert/';
const TV_API_URL = 'https://teaching-vacancies.service.gov.uk/api/v1/jobs.json';
const CONCURRENCY = 2;
const REQUEST_DELAY_MS = 300;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function text(html: string | undefined): string {
  return sanitizeJobDescription(String(html ?? '').replace(/<[^>]+>/g, ' ')).trim();
}

/** "26 September 2026" -> ISO date. */
function parseDate(value: string): string | undefined {
  const ms = Date.parse(`${value} 12:00 UTC`);
  return Number.isFinite(ms) ? new Date(ms).toISOString() : undefined;
}

export function parseNhsSearchPage(html: string): { jobs: NormalizedPortalJob[]; total: number } {
  const total = Number(html.match(/([\d,]+)\s+jobs?\s+found/i)?.[1]?.replace(/,/g, '') ?? 0);
  const jobs: NormalizedPortalJob[] = [];
  for (const card of html.split('data-test="search-result"').slice(1)) {
    const ref = card.match(/href="\/candidate\/jobadvert\/([A-Za-z0-9-]+)/)?.[1];
    const title = text(card.match(/data-test="search-result-job-title"[^>]*>([\s\S]*?)<\/a>/)?.[1]);
    const place = card.match(/data-test="search-result-location"[\s\S]*?<h3[^>]*>([\s\S]*?)<div class="location-font-size">([\s\S]*?)<\/div>/);
    const employer = text(place?.[1]);
    const location = text(place?.[2]);
    if (!ref || !title || !employer) continue;
    const field = (name: string) => text(card.match(new RegExp(`data-test="search-result-${name}"[\\s\\S]*?<strong[^>]*>([\\s\\S]*?)</strong>`))?.[1]);
    const salary = field('salary');
    const contract = field('jobType');
    const pattern = field('workingPattern');
    jobs.push({
      title,
      company: employer,
      location: location ? `${location}, United Kingdom` : 'United Kingdom',
      remote: 'Unknown',
      type: /part/i.test(pattern) && !/full/i.test(pattern) ? 'Part-time' : 'Full-time',
      sourceUrl: `${NHS_JOB_URL}${ref}`,
      posted: parseDate(field('publicationDate')),
      description: [salary ? `Salary: ${salary}.` : '', contract ? `Contract: ${contract}.` : '', pattern ? `Working pattern: ${pattern}.` : ''].filter(Boolean).join(' '),
      ...postedSalaryFromText(salary, 'United Kingdom'),
      tags: ['NHSJobs', 'Healthcare', 'UK'],
      meta: [
        ['sector', 'healthcare'],
        ...metaPairs('contract_type', contract),
        ...metaPairs('employment_type', pattern.split(/\s*,\s*/)),
      ],
    });
  }
  return { jobs, total };
}

interface TeachingVacancy {
  title?: string;
  description?: string;
  datePosted?: string;
  employmentType?: string[];
  occupationalCategory?: string;
  industry?: string;
  baseSalary?: unknown;
  url?: string;
  hiringOrganization?: { name?: string | null } | null;
  jobLocation?: { address?: { addressLocality?: string | null; postalCode?: string | null } | null } | Array<{ address?: { addressLocality?: string | null } | null }> | null;
}

export function mapTeachingVacancy(vacancy: TeachingVacancy): NormalizedPortalJob | null {
  const title = String(vacancy.title ?? '').trim();
  const company = String(vacancy.hiringOrganization?.name ?? '').trim();
  const sourceUrl = String(vacancy.url ?? '').trim();
  if (!title || !company || !sourceUrl) return null;
  const places = (Array.isArray(vacancy.jobLocation) ? vacancy.jobLocation : [vacancy.jobLocation])
    .map((place) => String(place?.address?.addressLocality ?? '').trim())
    .filter(Boolean);
  const types = (vacancy.employmentType ?? []).join(' ');
  return {
    title,
    company,
    // Several places share the country: "Leeds; Bradford; United Kingdom".
    location: places.length > 0 ? `${Array.from(new Set(places)).join('; ')}${places.length > 1 ? ';' : ','} United Kingdom` : 'United Kingdom',
    remote: 'Unknown',
    type: /PART/i.test(types) && !/FULL/i.test(types) ? 'Part-time' : 'Full-time',
    sourceUrl,
    posted: vacancy.datePosted,
    description: sanitizeJobDescription(vacancy.description ?? ''),
    ...postedSalary(schemaOrgSalary(vacancy.baseSalary)),
    tags: ['TeachingVacancies', 'Education', 'UK'],
    meta: [['sector', 'education'], ...schemaOrgMeta({ ...vacancy, occupationalCategory: String(vacancy.occupationalCategory ?? '').replace(/_/g, ' '), industry: undefined })],
  };
}

async function fetchText(url: string, accept: string, headers: Record<string, string> = {}): Promise<{ body: string; fromCache: boolean }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: accept, ...headers },
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`${new URL(url).host} returned ${response.status} ${response.statusText}`);
  return { body: await response.text(), fromCache: response.fromCache };
}

/** Reads pages 1..N of a listing (N from the first page), a few at a time. */
async function readListing(source: string, fetchPage: (page: number) => Promise<{ jobs: NormalizedPortalJob[]; pages: number; fromCache: boolean }>): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let requests = 0;
  const read = async (page: number): Promise<number | null> => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      const { jobs, pages, fromCache } = await fetchPage(page);
      if (!fromCache) {
        requests += 1;
        await sleep(Number(process.env.UK_PUBLIC_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
      }
      const fresh = jobs.filter((job) => !byUrl.has(job.sourceUrl));
      for (const job of jobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: source, query: 'all', page, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates(source, fresh));
      return pages;
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[${source}] Failed page=${page}: ${String(error)}`);
      return null;
    }
  };
  const pages = Number(await read(1) ?? 0);
  let next = 2;
  await Promise.all(Array.from({ length: CONCURRENCY }, async () => {
    while (!stopReason && next <= pages) await read(next++);
  }));
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[${source}] ${byUrl.size} job(s) from ${pages} page(s), ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates(source, Array.from(byUrl.values()));
}

export function fetchAllNhsJobs(): Promise<ScrapedJob[]> {
  return readListing('NHSJobs', async (page) => {
    const url = `${process.env.NHS_JOBS_SEARCH_URL || NHS_SEARCH_URL}?keyword=&language=en&sort=publicationDateDesc&page=${page}`;
    const { body, fromCache } = await fetchText(url, 'text/html');
    const { jobs, total } = parseNhsSearchPage(body);
    return { jobs, pages: Math.ceil(total / 10), fromCache };
  });
}

export function fetchAllTeachingVacancies(): Promise<ScrapedJob[]> {
  return readListing('TeachingVacancies', async (page) => {
    const { body, fromCache } = await fetchText(`${process.env.TEACHING_VACANCIES_API_URL || TV_API_URL}?page=${page}`, 'application/json', { Referer: SITE_REFERER });
    const data = JSON.parse(body) as { data?: TeachingVacancy[]; meta?: { totalPages?: number } };
    const jobs = (data.data ?? []).map(mapTeachingVacancy).filter((job): job is NormalizedPortalJob => job !== null);
    return { jobs, pages: Number(data.meta?.totalPages ?? 1), fromCache };
  });
}
