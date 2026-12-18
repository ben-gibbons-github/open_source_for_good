import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag, type SeniorityLevel } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { getHostRateLimitRemainingMs, isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// MyCareersFuture is Singapore's national jobs portal (Workforce Singapore): ~92,000 open postings
// in September 2026, from shops, clinics, restaurants, logistics, construction and offices. Its
// public API lists 100 postings per request with the full description, employer and salary, all the
// way through the listing. It rate-limits at ~1.5 requests/s, so pages are read one at a time
// (~20 minutes for the listing), and a limit is waited out.
const API_URL = 'https://api.mycareersfuture.gov.sg/v2/jobs';
const PAGE_SIZE = 100;
const REQUEST_DELAY_MS = 700;
const MAX_RATE_LIMIT_PAUSES = 4;
const FALLBACK_RATE_LIMIT_WAIT_MS = 120_000;
const PAY_PERIODS: Record<string, string> = { monthly: 'month', annual: 'year', yearly: 'year', hourly: 'hour', daily: 'day' };

interface McfCompany { name?: string | null; ssicDescription2020?: string | null; employeeCount?: number | null }

interface McfJob {
  uuid?: string;
  title?: string;
  description?: string;
  postedCompany?: McfCompany | null;
  hiringCompany?: McfCompany | null;
  address?: {
    isOverseas?: boolean;
    overseasCountry?: string | null;
    districts?: Array<{ location?: string | null }>;
  } | null;
  salary?: { minimum?: number | null; maximum?: number | null; type?: { salaryType?: string | null } | null } | null;
  employmentTypes?: Array<{ employmentType?: string | null }>;
  categories?: Array<{ category?: string | null }>;
  positionLevels?: Array<{ position?: string | null }>;
  minimumYearsExperience?: number | null;
  numberOfVacancies?: number | null;
  flexibleWorkArrangements?: Array<{ flexibleWorkArrangement?: string | null }>;
  metadata?: { newPostingDate?: string | null; jobDetailsUrl?: string | null; isHideSalary?: boolean; isHideHiringEmployerName?: boolean } | null;
}

/** "EYE ZONE ELITE OPTICAL PTE. LTD." -> "Eye Zone Elite Optical Pte. Ltd." (names only in capitals). */
export function prettifyCompanyName(name: string): string {
  if (name !== name.toUpperCase() || !/[A-Z]{2}/.test(name)) return name;
  return name.toLowerCase().replace(/(^|[\s(/&-])(\p{L})/gu, (_match, separator: string, letter: string) => `${separator}${letter.toUpperCase()}`);
}

// Singapore's levels: an "Executive" is a professional, not a company officer.
const MCF_LEVELS: Record<string, SeniorityLevel> = {
  'fresh/entry level': 'entry', 'junior executive': 'entry', 'executive': 'mid', 'professional': 'mid', 'senior executive': 'senior',
  'manager': 'manager', 'middle management': 'manager', 'senior management': 'director', 'intern': 'intern', 'trainee': 'intern',
};

function mcfMeta(job: McfJob, categories: string[]): JobMetaTag[] {
  const employer = job.hiringCompany?.name ? job.hiringCompany : job.postedCompany;
  const levels = (job.positionLevels ?? []).map((entry) => String(entry.position ?? '').trim()).filter(Boolean);
  const level = levels.map((name) => MCF_LEVELS[name.toLowerCase()]).find(Boolean);
  const years = Number(job.minimumYearsExperience);
  const openings = Number(job.numberOfVacancies);
  const staff = Number(employer?.employeeCount);
  return [
    ...(level ? metaPairs('seniority', level) : []),
    ...metaPairs('experience_level', levels),
    ...(Number.isFinite(years) && years > 0 ? metaPairs('experience_years', `${years}+`) : []),
    ...metaPairs('employment_type', (job.employmentTypes ?? []).map((entry) => String(entry.employmentType ?? ''))),
    ...metaPairs('category', categories),
    ...metaPairs('industry', String(employer?.ssicDescription2020 ?? '').trim().toLowerCase().replace(/^\w/, (letter) => letter.toUpperCase())),
    ...(Number.isFinite(staff) && staff > 0 ? metaPairs('org_size', String(staff)) : []),
    ...(Number.isFinite(openings) && openings > 1 ? metaPairs('openings', String(openings)) : []),
    ...metaPairs('flexible_work', (job.flexibleWorkArrangements ?? []).map((entry) => String(entry.flexibleWorkArrangement ?? ''))),
  ];
}

export function mapMcfJob(job: McfJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const hiring = job.metadata?.isHideHiringEmployerName ? '' : String(job.hiringCompany?.name ?? '').trim();
  const company = prettifyCompanyName(hiring || String(job.postedCompany?.name ?? '').trim());
  const sourceUrl = String(job.metadata?.jobDetailsUrl ?? '').trim() || (job.uuid ? `https://www.mycareersfuture.gov.sg/job/${job.uuid}` : '');
  if (!title || !company || !sourceUrl) return null;
  const district = (job.address?.districts ?? []).map((entry) => String(entry.location ?? '').trim()).find((name) => name && !/islandwide/i.test(name));
  const location = job.address?.isOverseas && job.address.overseasCountry
    ? String(job.address.overseasCountry)
    : district ? `${district}, Singapore` : 'Singapore';
  const types = (job.employmentTypes ?? []).map((entry) => String(entry.employmentType ?? '')).join(' ');
  const salary = job.metadata?.isHideSalary ? null : job.salary;
  const categories = (job.categories ?? []).map((entry) => String(entry.category ?? '').trim()).filter(Boolean);
  return {
    title,
    company,
    location,
    remote: 'Unknown',
    type: /part/i.test(types) && !/full/i.test(types) ? 'Part-time' : /full/i.test(types) ? 'Full-time' : types || 'Unknown',
    sourceUrl,
    posted: job.metadata?.newPostingDate ?? undefined,
    salaryMin: Number(salary?.minimum) > 0 ? Number(salary?.minimum) : undefined,
    salaryMax: Number(salary?.maximum) > 0 ? Number(salary?.maximum) : undefined,
    salaryCurrency: salary ? 'SGD' : undefined,
    salaryPeriod: salary ? PAY_PERIODS[String(salary.type?.salaryType ?? '').toLowerCase()] : undefined,
    description: sanitizeJobDescription(job.description ?? ''),
    tags: ['MyCareersFuture', 'SG', ...categories],
    meta: mcfMeta(job, categories),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(page: number): Promise<{ jobs: McfJob[]; total: number; fromCache: boolean }> {
  const url = `${process.env.MCF_API_URL || API_URL}?limit=${PAGE_SIZE}&page=${page}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`MyCareersFuture returned ${response.status} ${response.statusText}`);
  const data = await response.json() as { results?: McfJob[]; total?: number };
  return { jobs: data.results ?? [], total: Number(data.total ?? 0), fromCache: response.fromCache };
}

export async function fetchAllMyCareersFutureJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let requests = 0;
  let pauses = 0;
  const read = async (page: number): Promise<number | null> => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      const { jobs, total, fromCache } = await fetchPage(page);
      if (!fromCache) {
        requests += 1;
        await sleep(Number(process.env.MCF_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
      }
      const mapped = jobs.map(mapMcfJob).filter((job): job is NormalizedPortalJob => job !== null);
      const fresh = mapped.filter((job) => !byUrl.has(job.sourceUrl));
      for (const job of mapped) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: 'MyCareersFuture', query: 'all', page, jobsFound: mapped.length, sourceUrls: mapped.map((job) => job.sourceUrl) });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('MyCareersFuture', fresh));
      return total;
    } catch (error) {
      if (!isRateLimitedScrapeError(error)) {
        scrapeLog.warn(`[MyCareersFuture] Failed page=${page}: ${String(error)}`);
        return null;
      }
      if (++pauses > MAX_RATE_LIMIT_PAUSES) {
        stopReason = 'rate-limited';
        return null;
      }
      const waitMs = getHostRateLimitRemainingMs(`${process.env.MCF_API_URL || API_URL}`) || FALLBACK_RATE_LIMIT_WAIT_MS;
      scrapeLog.warn(`[MyCareersFuture] Rate limited; waiting ${Math.round(waitMs / 1000)}s (pause ${pauses}/${MAX_RATE_LIMIT_PAUSES}).`);
      await sleep(waitMs);
      return read(page);
    }
  };

  const total = await read(0);
  const pages = Math.ceil(Number(total ?? 0) / PAGE_SIZE);
  for (let page = 1; page < pages && !stopReason; page += 1) await read(page);

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[MyCareersFuture] ${byUrl.size} job(s) from ${pages} page(s), ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('MyCareersFuture', Array.from(byUrl.values()));
}
