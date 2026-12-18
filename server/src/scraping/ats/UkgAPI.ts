// DISABLED (UKG): do not scrape this source. Why: robots.txt disallows */JobBoardView, the only way
// UKG boards list their jobs. Only re-enable if its robots.txt comes to allow the pages it needs. It
// is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached, isStreamedJobs } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// UKG (UltiPro) Recruiting job boards: {host}.ultipro.com/{tenant}/JobBoard/{boardGuid}, listed as
// `host|tenant|boardGuid` in data/ats-discovery/ukg.txt. The board's search endpoint pages 50
// jobs at a time; the employer's name is the alt text of the board's logo.
const PAGE_SIZE = 50;
const MAX_PAGES_PER_BOARD = 40;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 300;

interface UkgBoard { host: string; tenant: string; guid: string }
interface UkgLocation {
  LocalizedDescription?: string | null;
  Address?: { City?: string | null; State?: { Code?: string | null } | null; Country?: { Name?: string | null } | null } | null;
  Coordinates?: { Latitude?: number; Longitude?: number } | null;
}
interface UkgOpportunity {
  Id?: string;
  Title?: string;
  FullTime?: boolean;
  JobCategoryName?: string | null;
  Locations?: UkgLocation[];
  PostedDate?: string;
  BriefDescription?: string | null;
  JobLocationType?: number | null;
  Featured?: boolean;
}

function parseBoard(line: string): UkgBoard | null {
  const [host, tenant, guid] = line.split('|').map((part) => part.trim());
  return /^recruiting2?$/.test(host ?? '') && tenant && guid ? { host, tenant, guid: guid.toLowerCase() } : null;
}

function boardUrl(board: UkgBoard): string {
  return `https://${board.host}.ultipro.com/${board.tenant}/JobBoard/${board.guid}`;
}

function searchBody(skip: number): string {
  return JSON.stringify({
    opportunitySearch: {
      Top: PAGE_SIZE,
      Skip: skip,
      QueryString: '',
      OrderBy: [{ Value: 'postedDateDesc', PropertyName: 'PostedDate', Ascending: false }],
      Filters: [4, 5, 6].map((fieldName) => ({ t: 'TermsSearchFilterDto', fieldName, extra: null, values: [] })),
    },
    matchCriteria: { PreferredJobs: [], Educations: [], LicenseAndCertifications: [], Skills: [], hasNoLicenses: false, SkippedSkills: [] },
  });
}

async function fetchSearchPage(board: UkgBoard, skip: number): Promise<{ jobs: UkgOpportunity[]; total: number }> {
  const url = `${boardUrl(board)}/JobBoardView/LoadSearchResults`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(30_000),
    headers: { 'Content-Type': 'application/json; charset=utf-8', Accept: 'application/json' },
    body: searchBody(skip),
  });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const payload = await response.json() as { opportunities?: UkgOpportunity[]; totalCount?: number };
  return { jobs: payload.opportunities ?? [], total: Number(payload.totalCount ?? 0) };
}

async function fetchEmployerName(board: UkgBoard): Promise<string> {
  try {
    const response = await scraperFetch(`${boardUrl(board)}/`, {
      method: 'GET',
      signal: AbortSignal.timeout(30_000),
      headers: { Accept: 'text/html' },
    });
    const html = response.ok ? await response.text() : '';
    const name = html.match(/alt="([^"]{1,160})"\s+data-automation="navbar-(?:small|large)-logo"/)?.[1]?.trim();
    return name || prettifyCompanySlug(board.tenant);
  } catch {
    return prettifyCompanySlug(board.tenant);
  }
}

function formatLocation(location: UkgLocation): string {
  const address = location.Address;
  const parts = [address?.City, address?.State?.Code, address?.Country?.Name].map((part) => String(part ?? '').trim()).filter(Boolean);
  return parts.length > 0 ? parts.join(', ') : String(location.LocalizedDescription ?? '').trim();
}

function mapOpportunity(board: UkgBoard, employer: string, job: UkgOpportunity): NormalizedPortalJob | null {
  const title = String(job.Title ?? '').trim();
  if (!job.Id || !title) return null;
  const locations = (job.Locations ?? []).map(formatLocation).filter(Boolean);
  const coordinates = job.Locations?.[0]?.Coordinates;
  const location = Array.from(new Set(locations)).join('; ') || 'Unknown';
  return {
    title,
    company: employer,
    location,
    remote: /remote/i.test(location) ? 'Remote' : 'Unknown',
    type: job.FullTime === false ? 'Part-time' : 'Full-time',
    sourceUrl: `${boardUrl(board)}/OpportunityDetail?opportunityId=${job.Id}`,
    posted: job.PostedDate,
    description: sanitizeJobDescription(job.BriefDescription ?? ''),
    tags: ['UKG', ...(job.JobCategoryName ? [String(job.JobCategoryName).trim()] : [])],
    meta: [
      ...metaPairs('category', job.JobCategoryName ?? ''),
      ...metaPairs('employment_type', job.FullTime === true ? 'full-time' : job.FullTime === false ? 'part-time' : ''),
      ...(job.Featured ? ['featured'] : []),
    ],
    lat: Number.isFinite(coordinates?.Latitude) ? coordinates?.Latitude : undefined,
    lon: Number.isFinite(coordinates?.Longitude) ? coordinates?.Longitude : undefined,
  };
}

async function fetchUkgBoard(board: UkgBoard): Promise<NormalizedPortalJob[]> {
  const first = await fetchSearchPage(board, 0);
  if (first.jobs.length === 0) return [];
  const employer = await fetchEmployerName(board);
  const all = [...first.jobs];
  for (let page = 1; page < MAX_PAGES_PER_BOARD && page * PAGE_SIZE < first.total && !isScrapeDeadlineReached(); page += 1) {
    const next = await fetchSearchPage(board, page * PAGE_SIZE);
    if (next.jobs.length === 0) break;
    all.push(...next.jobs);
  }
  return all.map((job) => mapOpportunity(board, employer, job)).filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllUkgJobs(): Promise<ScrapedJob[]> {
  const lines = [...parseCsvEnv(process.env.UKG_BOARDS), ...readPlatformDiscoveryLines('ukg')];
  const boards = Array.from(new Map(lines.map(parseBoard).filter((board): board is UkgBoard => board !== null)
    .map((board) => [`${board.tenant.toLowerCase()}|${board.guid}`, board])).values());
  const jobs = await scrapeBoards({
    source: 'UKG',
    boards,
    describeBoard: (board) => `${board.tenant}/${board.guid}`,
    concurrency: Number(process.env.UKG_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.UKG_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchUkgBoard,
  });
  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) dedup.set(job.source_url, job);
  return Array.from(dedup.values());
}
