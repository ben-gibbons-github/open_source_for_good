import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchPortalJobsFromEndpointList } from '../core/GenericEndpointPortalAPI.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scrapedJobCount } from '../core/ScrapeRunContext.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

// Workable answers 429 at a few dozen requests/second; stay well under that.
const DEFAULT_WORKABLE_CONCURRENCY = 3;
const DEFAULT_WORKABLE_REQUEST_DELAY_MS = 400;

interface WorkableAccount {
  name?: string;
  jobs?: Array<Record<string, unknown>>;
}

function getWorkableLocation(job: Record<string, unknown>): string {
  const parts = [job.city, job.state, job.country]
    .map((value) => String(value ?? '').trim())
    .filter(Boolean);
  return parts.length > 0 ? parts.join(', ') : 'Unknown';
}

function mapWorkableJob(board: string, company: string, job: Record<string, unknown>): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const sourceUrl = String(job.url ?? job.shortlink ?? job.application_url ?? '').trim();
  if (!title || !sourceUrl) return null;
  const location = getWorkableLocation(job);
  return {
    title,
    company: company || prettifyCompanySlug(board),
    location,
    remote: job.telecommuting === true || /remote/i.test(location) ? 'Remote' : 'Unknown',
    type: String(job.employment_type ?? 'Unknown'),
    sourceUrl,
    posted: String(job.published_on ?? job.created_at ?? '') || undefined,
    description: String(job.description ?? ''),
    tags: ['Workable', job.department, job.function].map((tag) => String(tag ?? '').trim()).filter(Boolean),
    meta: [
      ...seniorityPairs(typeof job.experience === 'string' ? job.experience : ''),
      ...metaPairs('industry', typeof job.industry === 'string' ? job.industry : ''),
      ...metaPairs('category', typeof job.function === 'string' ? job.function : ''),
      ...metaPairs('department', typeof job.department === 'string' ? job.department : ''),
      ...metaPairs('education', typeof job.education === 'string' ? job.education : ''),
      ...metaPairs('employment_type', typeof job.employment_type === 'string' ? job.employment_type : ''),
      ...(job.telecommuting === true ? metaPairs('workplace_type', 'remote') : []),
    ],
  };
}

/** One account's open jobs. www.workable.com/api/accounts/{slug} 302s to this widget endpoint; call it directly. */
export async function fetchWorkableBoard(board: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const payload = await fetchJson(
    `https://apply.workable.com/api/v1/widget/accounts/${encodeURIComponent(board)}?details=true`,
  ) as WorkableAccount;
  const company = boardName || String(payload.name ?? '').trim();
  return (payload.jobs ?? [])
    .map((job) => mapWorkableJob(board, company, job))
    .filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllWorkableJobs(): Promise<ScrapedJob[]> {
  const boards = Array.from(new Set([
    ...parseCsvEnv(process.env.WORKABLE_BOARDS),
    ...getDiscoveredCompanySlugs('workable'),
  ]));

  // A name in data/ats-discovery/workable.txt (`slug|Name`) wins over the account's: it tells same-named employers apart.
  const names = getDiscoveredBoardNames('workable');
  // www.workable.com/api/accounts/{slug} 302s to this widget endpoint; call it directly.
  const jobs = await scrapeBoards({
    source: 'Workable',
    boards,
    concurrency: Number(process.env.WORKABLE_CONCURRENCY || DEFAULT_WORKABLE_CONCURRENCY),
    requestDelayMs: Number(process.env.WORKABLE_REQUEST_DELAY_MS || DEFAULT_WORKABLE_REQUEST_DELAY_MS),
    fetchBoard: (board) => fetchWorkableBoard(board, names.get(board)),
  });
  if (scrapedJobCount(jobs) > 0) return jobs;

  const direct = await fetchPortalJobsFromEndpointList({
    source: 'Workable',
    envVar: 'WORKABLE_FEED_ENDPOINTS',
  });

  if (direct.length > 0) {
    return direct;
  }

  return fetchPortalFallbackJobs('Workable', (url) => /apply\.workable\.com/i.test(url));
}
