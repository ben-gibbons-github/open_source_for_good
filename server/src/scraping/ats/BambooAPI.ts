// DISABLED (Bamboo): do not scrape this source. Why: BambooHR marks every careers page, the job list
// and each job alike, <meta name="robots" content="noindex">, asking search engines to keep its
// customers' job pages out of search, and we are a job search engine. Only re-enable if BambooHR
// drops the tag or gives written permission. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isStreamedJobs } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// BambooHR hosts careers pages for tens of thousands of small and mid-size companies
// at {slug}.bamboohr.com (slugs in data/ats-discovery/bamboo.txt). The list endpoint
// has titles and locations; each job's detail adds the description and posting date;
// the careers page's og:site_name gives the company's display name.
const DEFAULT_CONCURRENCY = 6;
const DEFAULT_REQUEST_DELAY_MS = 200;
const DEFAULT_MAX_DETAILS_PER_BOARD = 60;
const DETAIL_DELAY_MS = 100;

interface BambooListJob {
  id?: string;
  jobOpeningName?: string;
  departmentLabel?: string;
  employmentStatusLabel?: string;
  location?: { city?: string | null; state?: string | null };
  atsLocation?: { country?: string | null; state?: string | null; province?: string | null; city?: string | null };
  isRemote?: boolean | null;
}

interface BambooDetail {
  description?: string;
  compensation?: string | null;
  minimumExperience?: string | null;
  datePosted?: string;
  location?: { city?: string | null; state?: string | null; addressCountry?: string | null };
}

function decodeEntities(value: string): string {
  return value
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#0?39;|&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>');
}

async function getJson<T>(url: string): Promise<T> {
  // Unknown companies redirect to bamboohr.com's homepage: treat that as a missing board.
  const response = await scraperFetch(url, {
    method: 'GET',
    redirect: 'manual',
    signal: AbortSignal.timeout(20_000),
    headers: { Accept: 'application/json' },
  });
  if (response.status >= 300 && response.status < 400) {
    throw new HttpStatusError(404, url, 'redirected (no such BambooHR company)');
  }
  if (!response.ok) {
    throw new HttpStatusError(response.status, url, response.statusText);
  }
  return response.json() as Promise<T>;
}

async function fetchCompanyName(slug: string): Promise<string> {
  try {
    const response = await scraperFetch(`https://${slug}.bamboohr.com/careers`, {
      method: 'GET',
      redirect: 'manual',
      signal: AbortSignal.timeout(20_000),
      headers: { Accept: 'text/html' },
    });
    const html = response.ok ? await response.text() : '';
    const name = html.match(/og:site_name"\s+content="([^"]{1,120})"/)?.[1]?.trim();
    return name ? decodeEntities(name) : prettifyCompanySlug(slug);
  } catch {
    return prettifyCompanySlug(slug);
  }
}

function formatLocation(listJob: BambooListJob, detail: BambooDetail | null): string {
  const place = detail?.location ?? {};
  const ats = listJob.atsLocation ?? {};
  const parts = [
    place.city || listJob.location?.city || ats.city,
    place.state || listJob.location?.state || ats.state || ats.province,
    place.addressCountry || ats.country,
  ].map((part) => String(part ?? '').trim()).filter(Boolean);
  return Array.from(new Set(parts)).join(', ') || (listJob.isRemote ? 'Remote' : 'Unknown');
}

async function fetchBambooBoard(slug: string, maxDetails: number): Promise<NormalizedPortalJob[]> {
  const list = await getJson<{ result?: BambooListJob[] }>(`https://${slug}.bamboohr.com/careers/list`);
  const openings = (list.result ?? []).filter((job) => job.id && job.jobOpeningName);
  if (openings.length === 0) return [];

  const company = await fetchCompanyName(slug);
  const jobs: NormalizedPortalJob[] = [];
  for (const [index, opening] of openings.entries()) {
    let detail: BambooDetail | null = null;
    if (index < maxDetails) {
      if (index > 0) await new Promise((resolve) => setTimeout(resolve, DETAIL_DELAY_MS));
      try {
        detail = (await getJson<{ result?: { jobOpening?: BambooDetail } }>(`https://${slug}.bamboohr.com/careers/${opening.id}/detail`)).result?.jobOpening ?? null;
      } catch {
        detail = null;
      }
    }
    const location = formatLocation(opening, detail);
    const description = [
      sanitizeJobDescription(detail?.description ?? ''),
      detail?.compensation ? `Compensation: ${detail.compensation}` : '',
    ].filter(Boolean).join('\n');
    jobs.push({
      title: String(opening.jobOpeningName).trim(),
      company,
      location,
      remote: opening.isRemote || /remote/i.test(location) ? 'Remote' : 'Unknown',
      type: String(opening.employmentStatusLabel ?? '').trim() || 'Full-time',
      sourceUrl: `https://${slug}.bamboohr.com/careers/${opening.id}`,
      posted: detail?.datePosted,
      description,
      tags: ['BambooHR', ...(opening.departmentLabel ? [String(opening.departmentLabel).trim()] : [])],
      ...postedSalaryFromText(detail?.compensation, location),
      meta: [
        ...seniorityPairs(detail?.minimumExperience ?? ''),
        ...metaPairs('department', opening.departmentLabel ?? ''),
        ...metaPairs('employment_type', opening.employmentStatusLabel ?? ''),
      ],
    });
  }
  return jobs;
}

export async function fetchAllBambooJobs(): Promise<ScrapedJob[]> {
  const configured = parseCsvEnv(process.env.BAMBOO_BOARDS);
  const boards = Array.from(new Set([...configured, ...getDiscoveredCompanySlugs('bamboo')]));
  const maxDetails = Math.max(0, Number(process.env.BAMBOO_MAX_DETAILS_PER_BOARD ?? DEFAULT_MAX_DETAILS_PER_BOARD));

  const jobs = await scrapeBoards({
    source: 'Bamboo',
    boards,
    concurrency: Number(process.env.BAMBOO_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.BAMBOO_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (slug) => fetchBambooBoard(slug, maxDetails),
  });

  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) dedup.set(job.source_url, job);
  return Array.from(dedup.values());
}
