import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchPortalJobsFromEndpointList } from '../core/GenericEndpointPortalAPI.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scrapedJobCount } from '../core/ScrapeRunContext.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

const DEFAULT_BREEZY_CONCURRENCY = 6;

interface BreezyNamed {
  name?: string;
}

interface BreezyLocation {
  name?: string;
  city?: string;
  is_remote?: boolean;
  country?: BreezyNamed;
  state?: BreezyNamed;
}

interface BreezyPosition {
  name?: string;
  url?: string;
  published_date?: string;
  type?: BreezyNamed | string;
  location?: BreezyLocation;
  department?: string | null;
  salary?: string;
  company?: BreezyNamed;
}

function mapBreezyPosition(board: string, position: BreezyPosition, boardName?: string): NormalizedPortalJob | null {
  const title = String(position.name ?? '').trim();
  const sourceUrl = String(position.url ?? '').trim();
  if (!title || !sourceUrl) return null;
  const location = String(position.location?.name ?? '').trim()
    || [position.location?.city, position.location?.state?.name, position.location?.country?.name].filter(Boolean).join(', ')
    || 'Unknown';
  const type = typeof position.type === 'string' ? position.type : String(position.type?.name ?? 'Unknown');
  const salary = String(position.salary ?? '').trim();
  return {
    title,
    company: boardName || String(position.company?.name ?? '').trim() || prettifyCompanySlug(board),
    location,
    remote: position.location?.is_remote || /remote/i.test(location) ? 'Remote' : 'Unknown',
    type,
    sourceUrl,
    posted: position.published_date,
    // The public JSON feed has no description; salary is the most useful detail it does have.
    description: salary ? `Salary: ${salary}` : '',
    ...postedSalaryFromText(salary, location),
    tags: ['Breezy', String(position.department ?? '').trim()].filter(Boolean),
    meta: [
      ...metaPairs('department', position.department ?? ''),
      ...metaPairs('employment_type', type === 'Unknown' ? '' : type),
    ],
  };
}

/** One board's open jobs. */
export async function fetchBreezyBoard(board: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const payload = await fetchJson(`https://${encodeURIComponent(board)}.breezy.hr/json`);
  return (Array.isArray(payload) ? payload as BreezyPosition[] : [])
    .map((position) => mapBreezyPosition(board, position, boardName))
    .filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllBreezyJobs(): Promise<ScrapedJob[]> {
  const boards = Array.from(new Set([
    ...parseCsvEnv(process.env.BREEZY_BOARDS),
    ...getDiscoveredCompanySlugs('breezy'),
  ]));

  // A name given in the board file wins: it tells apart employers whose own names are shared with another company.
  const names = getDiscoveredBoardNames('breezy');
  const jobs = await scrapeBoards({
    source: 'Breezy',
    boards,
    concurrency: Number(process.env.BREEZY_CONCURRENCY || DEFAULT_BREEZY_CONCURRENCY),
    fetchBoard: (board) => fetchBreezyBoard(board, names.get(board)),
  });
  if (scrapedJobCount(jobs) > 0) return jobs;

  const direct = await fetchPortalJobsFromEndpointList({
    source: 'Breezy',
    envVar: 'BREEZY_FEED_ENDPOINTS',
  });

  if (direct.length > 0) {
    return direct;
  }

  return fetchPortalFallbackJobs('Breezy', (url) => /breezy\.hr/i.test(url));
}
