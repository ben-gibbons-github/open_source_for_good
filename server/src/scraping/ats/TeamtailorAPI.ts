import type { ScrapedJob } from '../core/ScrapedJob.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { schemaOrgMeta, schemaOrgSalary } from '../core/SchemaOrgJobPosting.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isStreamedJobs } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// Teamtailor career sites ({slug}.teamtailor.com, slugs in data/ats-discovery/teamtailor.txt)
// publish every open job as a JSON Feed with a schema.org JobPosting per item, 100 a page: the feed's next_url
// names the next page (until 2026-10-10 only the first was read, so boards past 100 jobs stopped there).
const DEFAULT_CONCURRENCY = 6;
const DEFAULT_REQUEST_DELAY_MS = 200;
const MAX_FEED_PAGES = 50;

interface PostalAddress { addressLocality?: string; addressRegion?: string; addressCountry?: string | { name?: string } }
interface JobPosting {
  hiringOrganization?: { name?: string };
  jobLocation?: { address?: PostalAddress } | Array<{ address?: PostalAddress }>;
  jobLocationType?: string;
  employmentType?: string | string[];
  baseSalary?: unknown;
  [field: string]: unknown;
}
interface FeedItem {
  title?: string;
  url?: string;
  date_published?: string;
  content_html?: string;
  _jobposting?: JobPosting;
}
interface Feed { title?: string; items?: FeedItem[]; next_url?: string }

function formatAddress(address: PostalAddress | undefined): string {
  if (!address) return '';
  const country = typeof address.addressCountry === 'object' ? address.addressCountry?.name : address.addressCountry;
  return [address.addressLocality, address.addressRegion, country].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
}

function formatEmploymentType(value: string | string[] | undefined): string {
  const raw = (Array.isArray(value) ? value[0] : value) ?? '';
  const normalized = String(raw).replace(/_/g, '-').toLowerCase();
  if (!normalized) return 'Full-time';
  return normalized.charAt(0).toUpperCase() + normalized.slice(1);
}

function mapFeedItem(item: FeedItem, feedTitle: string, slug: string, boardName?: string): NormalizedPortalJob | null {
  const title = String(item.title ?? '').trim();
  const sourceUrl = String(item.url ?? '').trim();
  if (!title || !sourceUrl) return null;
  const posting = item._jobposting ?? {};
  const locations = (Array.isArray(posting.jobLocation) ? posting.jobLocation : posting.jobLocation ? [posting.jobLocation] : [])
    .map((location) => formatAddress(location.address))
    .filter(Boolean);
  const isRemote = /telecommute/i.test(String(posting.jobLocationType ?? ''));
  return {
    title,
    company: boardName || String(posting.hiringOrganization?.name ?? '').trim() || feedTitle || prettifyCompanySlug(slug),
    location: Array.from(new Set(locations)).join('; ') || (isRemote ? 'Remote' : 'Unknown'),
    remote: isRemote ? 'Remote' : 'Unknown',
    type: formatEmploymentType(posting.employmentType),
    sourceUrl,
    posted: item.date_published,
    description: sanitizeJobDescription(item.content_html ?? ''),
    tags: ['Teamtailor'],
    ...postedSalary(schemaOrgSalary(posting.baseSalary)),
    meta: schemaOrgMeta(posting),
  };
}

export async function fetchTeamtailorBoard(slug: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const firstUrl = `https://${slug}.teamtailor.com/jobs.json`;
  const host = new URL(firstUrl).host;
  const jobs: NormalizedPortalJob[] = [];
  const seen = new Set<string>();
  let url: string | null = firstUrl;
  for (let page = 0; url && page < MAX_FEED_PAGES; page += 1) {
    seen.add(url);
    const response = await scraperFetch(url, {
      method: 'GET',
      redirect: 'manual',
      signal: AbortSignal.timeout(30_000),
      headers: { Accept: 'application/feed+json, application/json' },
    });
    // Sites that moved to a custom domain redirect; skip those like missing boards.
    if (response.status >= 300 && response.status < 400) throw new HttpStatusError(404, url, 'redirected');
    if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
    const feed = await response.json() as Feed;
    const feedTitle = String(feed.title ?? '').trim();
    jobs.push(...(feed.items ?? []).map((item) => mapFeedItem(item, feedTitle, slug, boardName)).filter((job): job is NormalizedPortalJob => job !== null));
    let next: URL | null = null;
    try {
      next = feed.next_url && (feed.items ?? []).length > 0 ? new URL(feed.next_url) : null;
    } catch {
      next = null;
    }
    url = next && next.host === host && !seen.has(next.href) ? next.href : null;
  }
  return jobs;
}

export async function fetchAllTeamtailorJobs(): Promise<ScrapedJob[]> {
  const configured = parseCsvEnv(process.env.TEAMTAILOR_BOARDS);
  const boards = Array.from(new Set([...configured, ...getDiscoveredCompanySlugs('teamtailor')]));
  // A name given in the board file wins: it tells apart employers whose own names are shared with another company.
  const names = getDiscoveredBoardNames('teamtailor');
  const jobs = await scrapeBoards({
    source: 'Teamtailor',
    boards,
    concurrency: Number(process.env.TEAMTAILOR_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.TEAMTAILOR_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (slug) => fetchTeamtailorBoard(slug, names.get(slug)),
  });
  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) dedup.set(job.source_url, job);
  return Array.from(dedup.values());
}
