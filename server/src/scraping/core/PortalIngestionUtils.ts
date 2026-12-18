import type { ScrapedJob } from './ScrapedJob.js';
import type { SalarySource } from './JobEnrichment.js';
import type { JobMetaTag } from './JobMetaTags.js';
import { parseSalaryField, type TextSalary } from './SalaryText.js';
import { sanitizeJobDescription } from './ScrapeDescriptionUtils.js';
import { repairMojibake } from './TextRepair.js';
import { scraperFetch } from './httpCache/ScraperHttpCache.js';

const FETCH_TIMEOUT_MS = 30_000;

export interface NormalizedPortalJob {
  title: string;
  company: string;
  location?: string;
  remote?: string;
  type?: string;
  sourceUrl: string;
  /** A stable id when sourceUrl changes between requests (see ScrapedJob.source_job_id). */
  sourceJobId?: string;
  posted?: string;
  salaryMin?: number;
  salaryMax?: number;
  salaryCurrency?: string;
  salaryPeriod?: string;
  salaryIsEstimated?: boolean;
  salarySource?: SalarySource;
  description?: string;
  /** 'job page' when the description is the posting's own whole text, fetched because the list gave only a stub. */
  descriptionSource?: 'job page';
  tags?: string[];
  /** Metadata tags (see JobMetaTags.ts). */
  meta?: JobMetaTag[];
  /** Coordinates when the source provides them; otherwise background geocoding fills them in. */
  lat?: number;
  lon?: number;
}

/** Thrown by fetchJson for non-2xx responses so callers can tell a dead board (404) from an outage. */
export class HttpStatusError extends Error {
  constructor(readonly status: number, readonly url: string, statusText = '') {
    super(`Fetch failed for ${url}: ${status} ${statusText}`.trim());
    this.name = 'HttpStatusError';
  }
}

const UPPERCASE_SLUG_WORDS = new Set(['ai', 'io', 'hq', 'uk', 'us', 'eu', 'usa', 'xr', 'vr', 'ml', 'hr', 'ngo', 'llc', 'gmbh', 'ag', 'bv', 'nyc', 'sf', 'api', 'crm', 'erp', 'saas', 'b2b']);

/** Best-effort display name for ATS boards that only expose a slug (e.g. "acme-ai" -> "Acme AI"). */
export function prettifyCompanySlug(slug: string): string {
  return String(slug ?? '')
    .trim()
    .split(/[-_\s]+/)
    .filter(Boolean)
    .map((word) => (UPPERCASE_SLUG_WORDS.has(word.toLowerCase())
      ? word.toUpperCase()
      : word.charAt(0).toUpperCase() + word.slice(1)))
    .join(' ');
}

/** Salary fields for a source's pay text ("$87k - $121k"); empty when it isn't readable pay. */
export function postedSalaryFromText(text: unknown, location?: string): Pick<NormalizedPortalJob, 'salaryMin' | 'salaryMax' | 'salaryCurrency' | 'salaryPeriod' | 'salarySource'> {
  const parsed = parseSalaryField(String(text ?? ''), { location });
  return parsed
    ? { salaryMin: parsed.min, salaryMax: parsed.max, salaryCurrency: parsed.currency, salaryPeriod: parsed.period, salarySource: 'posted' }
    : {};
}

/** Salary fields for pay a source states as structured data. */
export function postedSalary(salary: TextSalary | null, source: 'posted' | 'estimated' = 'posted'): Pick<NormalizedPortalJob, 'salaryMin' | 'salaryMax' | 'salaryCurrency' | 'salaryPeriod' | 'salarySource' | 'salaryIsEstimated'> {
  if (!salary) return {};
  return {
    salaryMin: salary.min, salaryMax: salary.max, salaryCurrency: salary.currency, salaryPeriod: salary.period, salarySource: source,
    ...(source === 'estimated' ? { salaryIsEstimated: true } : {}),
  };
}

function toScrapedJob(source: string, job: NormalizedPortalJob, lat: number, lon: number): ScrapedJob {
  return {
    name: repairMojibake(job.title || '') || 'Unknown Role',
    company_name: repairMojibake(job.company || '') || 'Unknown Company',
    location: job.location || 'Remote',
    remote: job.remote || 'Unknown',
    location_lat: Number.isFinite(job.lat) ? Number(job.lat) : lat,
    location_lon: Number.isFinite(job.lon) ? Number(job.lon) : lon,
    description: sanitizeJobDescription(repairMojibake(job.description || '')),
    type: job.type || 'Full-time',
    source,
    source_url: job.sourceUrl,
    ...(job.sourceJobId ? { source_job_id: job.sourceJobId } : {}),
    posted: job.posted || new Date().toISOString(),
    salary_min: job.salaryMin,
    salary_max: job.salaryMax,
    salary_currency: job.salaryCurrency,
    salary_period: job.salaryPeriod,
    salary_is_estimated: job.salaryIsEstimated,
    ...(job.salarySource ? { salary_source: job.salarySource } : {}),
    ...(job.descriptionSource ? { description_source: job.descriptionSource } : {}),
    ...(job.meta && job.meta.length > 0 ? { meta: job.meta } : {}),
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: Array.isArray(job.tags) ? job.tags.filter(Boolean) : []
  };
}

export function parseCsvEnv(value: string | undefined): string[] {
  if (!value) {
    return [];
  }
  return value
    .split(',')
    .map((x) => x.trim())
    .filter((x) => x.length > 0);
}

export async function normalizeJobsWithCoordinates(
  source: string,
  jobs: NormalizedPortalJob[],
): Promise<ScrapedJob[]> {
  // Keep ingestion non-blocking: do not wait on network geocoding during scraping.
  // Missing coordinates are backfilled later by background geocoding.
  return jobs.map((job) => toScrapedJob(source, job, 0, 0));
}

export async function fetchJson(url: string): Promise<unknown> {
  const res = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    headers: {
      Accept: 'application/json, text/plain, */*',
    },
  });

  // scraperFetch already logs the request and its status.
  if (!res.ok) {
    throw new HttpStatusError(res.status, url, res.statusText);
  }
  return res.json();
}
