import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { employerNameOrUnnamed } from '../core/UnnamedEmployer.js';
import { decodeEntities } from './EmployerSitesAPI.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isStreamedJobs } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// Paylocity career pages (recruiting.paylocity.com/recruiting/jobs/All/{companyGuid}; GUIDs in
// data/ats-discovery/paylocity.txt) embed every open job as `window.pageData`: one request per
// company. All companies share one host, so it's scraped gently. The employer is the page's title, unless the
// list names it (`guid|Name`): some boards keep a title like "All Jobs" or "DO NOT USE - ALL JOBS".
const CAREERS_URL = 'https://recruiting.paylocity.com/recruiting/jobs/All/';
const JOB_URL = 'https://recruiting.paylocity.com/Recruiting/Jobs/Details/';
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 500;

interface PaylocityJob {
  JobId?: number;
  JobTitle?: string;
  LocationName?: string;
  PublishedDate?: string;
  Description?: string;
  IsInternal?: boolean;
  IsRemote?: boolean;
  HiringDepartment?: string | null;
  JobLocation?: { Name?: string; Address?: { City?: string; State?: string; StateCode?: string; Country?: string; CountryCode?: string } };
}

/** Extracts the object literal assigned to `window.pageData` (balanced braces, string-aware). */
export function extractPaylocityPageData(html: string): { Jobs?: PaylocityJob[] } | null {
  const marker = 'window.pageData = ';
  const start = html.indexOf(marker);
  if (start < 0) return null;
  let depth = 0;
  let inString = false;
  let escaped = false;
  for (let i = start + marker.length; i < html.length; i += 1) {
    const ch = html[i];
    if (inString) {
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') inString = true;
    else if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        try {
          return JSON.parse(html.slice(start + marker.length, i + 1));
        } catch {
          return null;
        }
      }
    }
  }
  return null;
}

function formatLocation(job: PaylocityJob): string {
  const address = job.JobLocation?.Address;
  const parts = [address?.City, address?.StateCode || address?.State, address?.CountryCode || address?.Country]
    .map((part) => String(part ?? '').trim()).filter(Boolean);
  return parts.length > 0 ? parts.join(', ') : String(job.LocationName ?? job.JobLocation?.Name ?? '').trim() || 'Unknown';
}

export async function fetchPaylocityBoard(guid: string, listedName?: string): Promise<NormalizedPortalJob[]> {
  const url = `${CAREERS_URL}${guid}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(30_000),
    headers: { Accept: 'text/html' },
  });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const html = await response.text();
  const data = extractPaylocityPageData(html);
  if (!data) throw new HttpStatusError(404, url, 'no job data on page');
  const company = employerNameOrUnnamed(listedName
    || decodeEntities(html.match(/<title>([^<]{1,160})<\/title>/)?.[1] ?? '').replace(/\s*-\s*Job Opportunities\s*$/i, '').trim());

  return (data.Jobs ?? []).flatMap((job): NormalizedPortalJob[] => {
    const title = String(job.JobTitle ?? '').trim();
    if (!job.JobId || !title || job.IsInternal || !company) return [];
    const location = formatLocation(job);
    return [{
      title,
      company,
      location,
      remote: job.IsRemote || /remote/i.test(location) ? 'Remote' : 'Unknown',
      type: 'Full-time',
      sourceUrl: `${JOB_URL}${job.JobId}`,
      posted: job.PublishedDate,
      description: sanitizeJobDescription(job.Description ?? ''),
      tags: ['Paylocity', ...(job.HiringDepartment ? [String(job.HiringDepartment).trim()] : [])],
      meta: metaPairs('department', job.HiringDepartment ?? ''),
    }];
  });
}

export async function fetchAllPaylocityJobs(): Promise<ScrapedJob[]> {
  const boards = Array.from(new Set([...parseCsvEnv(process.env.PAYLOCITY_BOARDS), ...getDiscoveredCompanySlugs('paylocity')]));
  const names = getDiscoveredBoardNames('paylocity');
  const jobs = await scrapeBoards({
    source: 'Paylocity',
    boards,
    concurrency: Number(process.env.PAYLOCITY_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.PAYLOCITY_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (guid) => fetchPaylocityBoard(guid, names.get(guid)),
  });
  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) dedup.set(job.source_url, job);
  return Array.from(dedup.values());
}
