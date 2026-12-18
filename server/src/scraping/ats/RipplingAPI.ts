// DISABLED (Rippling): do not scrape this source. Why: Rippling's job boards link its User Terms,
// which bind site visitors and forbid extracting data from Rippling "for use outside of the Rippling
// Services, including through automated tools... or as part of any data aggregation service"
// (https://static-assets.ripplingcdn.com/legal/en-US/user_terms_of_service.html). Only re-enable with
// the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';

const DEFAULT_RIPPLING_CONCURRENCY = 4;
const RIPPLING_PAGE_SIZE = 100;
const RIPPLING_MAX_PAGES = 50;

interface RipplingLocation {
  name?: string;
  workplaceType?: string;
}

interface RipplingJob {
  id?: string;
  name?: string;
  url?: string;
  department?: { name?: string };
  locations?: RipplingLocation[];
}

interface RipplingBoardPage {
  items?: RipplingJob[];
  totalPages?: number;
}

// Locale path segments that were harvested as if they were board slugs.
const NON_BOARD_SLUGS = /^[a-z]{2}-[a-z]{2}$/;

function mapRipplingJob(board: string, job: RipplingJob): NormalizedPortalJob | null {
  const title = String(job.name ?? '').trim();
  if (!title || !job.id) return null;
  const locations = Array.isArray(job.locations) ? job.locations : [];
  const location = locations.map((entry) => String(entry.name ?? '').trim()).filter(Boolean).join(' / ') || 'Unknown';
  const isRemote = locations.some((entry) => /remote|hybrid/i.test(String(entry.workplaceType ?? '')));
  return {
    title,
    company: prettifyCompanySlug(board),
    location,
    remote: isRemote || /remote/i.test(location) ? 'Remote' : 'Unknown',
    type: 'Unknown',
    sourceUrl: String(job.url ?? `https://ats.rippling.com/${board}/jobs/${job.id}`),
    description: '',
    tags: ['Rippling', String(job.department?.name ?? '').trim()].filter(Boolean),
  };
}

async function fetchRipplingBoard(board: string): Promise<NormalizedPortalJob[]> {
  const jobs: NormalizedPortalJob[] = [];
  for (let page = 0; page < RIPPLING_MAX_PAGES; page += 1) {
    if (page > 0 && isScrapeDeadlineReached()) break;
    const payload = await fetchJson(
      `https://ats.rippling.com/api/v2/board/${encodeURIComponent(board)}/jobs?page=${page}&pageSize=${RIPPLING_PAGE_SIZE}`,
    ) as RipplingBoardPage;
    const items = Array.isArray(payload.items) ? payload.items : [];
    for (const item of items) {
      const mapped = mapRipplingJob(board, item);
      if (mapped) jobs.push(mapped);
    }
    if (items.length === 0 || page + 1 >= Number(payload.totalPages ?? 1)) break;
  }
  return jobs;
}

export async function fetchAllRipplingJobs(): Promise<ScrapedJob[]> {
  const configured = parseCsvEnv(process.env.RIPPLING_BOARDS);
  const boards = Array.from(new Set([...configured, ...getDiscoveredCompanySlugs('rippling')]))
    .filter((board) => !NON_BOARD_SLUGS.test(board));

  return scrapeBoards({
    source: 'Rippling',
    boards,
    concurrency: Number(process.env.RIPPLING_CONCURRENCY || DEFAULT_RIPPLING_CONCURRENCY),
    fetchBoard: fetchRipplingBoard,
  });
}
