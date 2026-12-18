import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { cellText } from './HrmDirectAPI.js';

// Freshteam career sites ({sub}.freshteam.com/jobs; Freshworks' ATS, many Indian and US small firms). robots.txt allows
// /jobs and disallows the rest. The jobs page lists every opening as a card (title, department, place, work type, a
// teaser); a posting's own page (/jobs/{id}/{slug}) gives its description. Freshworks' terms bind its customers, and the
// career pages link none (terms/SourceTerms.ts). Sites: `host|Name` lines in data/ats-discovery/freshteam.txt, or
// FRESHTEAM_SITES (which then replaces the list).

const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 500;
// A posting's page is kept 30 days in the HTTP cache, and at most FRESHTEAM_DETAILS_PER_RUN are read from the sites a run;
// a job filled this way keeps its text when a later run doesn't reach its page (ScrapedJobsDb.withPageDescription).
const DETAIL_CACHE_DAYS = 30;
const DEFAULT_DETAILS_PER_RUN = 5_000;
let detailsFetchedThisRun = 0;

export interface FreshteamSite {
  host: string;
  name: string;
}

export interface FreshteamCard {
  path: string;
  title: string;
  department: string;
  location: string;
  workType: string;
  remote: boolean;
  teaser: string;
}

export function parseFreshteamSiteLine(line: string): FreshteamSite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  return /^[a-z0-9-]+\.freshteam\.com$/i.test(host ?? '') ? { host: host.toLowerCase(), name: nameParts.join('|') } : null;
}

function getSites(): FreshteamSite[] {
  const parse = (lines: string[]) => lines.map(parseFreshteamSiteLine).filter((site): site is FreshteamSite => site !== null);
  const only = parse(parseCsvEnv(process.env.FRESHTEAM_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('freshteam'));
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

/** The site's name from its page title ("Careers - 10times" -> "10times"). */
export function freshteamSiteName(html: string): string {
  const title = html.match(/<meta property="og:title" content=\s*"([^"]*)"/)?.[1] ?? html.match(/<title>([\s\S]*?)<\/title>/)?.[1] ?? '';
  return cellText(title).replace(/^(?:careers?|jobs)\s*(?:-|–|—|\||at|@)\s*/i, '').replace(/\s*(?:-|–|—|\|)\s*(?:careers?|jobs)$/i, '').trim();
}

/** The jobs page's cards, each with the department heading it sits under. */
export function parseFreshteamCards(html: string): FreshteamCard[] {
  const cards: FreshteamCard[] = [];
  let department = '';
  for (const match of html.matchAll(/<h5>([\s\S]*?)(?:<span|<\/h5>)|<a href="(\/jobs\/[^"]+)" class="heading"([^>]*)>([\s\S]*?)<\/a>/g)) {
    if (match[1] !== undefined) {
      department = cellText(match[1]);
      continue;
    }
    const attrs = match[3];
    const body = match[4];
    const title = cellText(body.match(/<div class="job-title">([\s\S]*?)<\/div>/)?.[1] ?? '');
    if (!title) continue;
    const info = body.match(/<div class="location-info">([\s\S]*?)<\/div>/)?.[1] ?? '';
    const [place, workType] = info.split(/<br\s*\/?>/i).map(cellText);
    cards.push({
      path: match[2],
      title,
      department,
      location: place || cellText(attrs.match(/data-portal-location="([^"]*)"/)?.[1] ?? ''),
      workType: workType ?? '',
      remote: /data-portal-remote-location=["']?true/i.test(attrs),
      teaser: cellText(body.match(/<div class="job-desc text">([\s\S]*?)<\/div>/)?.[1] ?? ''),
    });
  }
  return cards;
}

function employmentType(text: string): string {
  if (/part/i.test(text)) return 'Part-time';
  if (/intern/i.test(text)) return 'Internship';
  if (/contract|temporary|freelanc/i.test(text)) return 'Contract';
  return 'Full-time';
}

export function mapFreshteamCard(site: FreshteamSite, pageName: string, card: FreshteamCard): NormalizedPortalJob {
  return {
    title: card.title,
    company: site.name || pageName,
    location: card.location || (card.remote ? 'Remote' : 'Unknown'),
    remote: card.remote ? 'Remote' : 'Unknown',
    type: employmentType(card.workType),
    sourceUrl: `https://${site.host}${card.path}`,
    // Filled from the posting's own page while the run's allowance lasts (fetchDetails); until then the list's teaser.
    description: card.teaser,
    tags: ['Freshteam', card.department].filter(Boolean),
    meta: metaPairs('department', card.department),
  };
}

/** A posting page's description: the job-details-content block, without the template's own error lines. */
export function freshteamDescription(html: string): string {
  const start = html.indexOf('<div class="job-details-content');
  if (start < 0) return '';
  const end = html.indexOf('<footer', start);
  const body = html.slice(html.indexOf('>', start) + 1, end > start ? end : undefined)
    .replace(/<div[^>]*>\s*Liquid error:[^<]*<\/div>/g, '');
  return sanitizeJobDescription(body);
}

async function fetchDetails(jobs: NormalizedPortalJob[]): Promise<void> {
  const cap = Number(process.env.FRESHTEAM_DETAILS_PER_RUN ?? DEFAULT_DETAILS_PER_RUN);
  for (const job of jobs) {
    if (isScrapeDeadlineReached() || detailsFetchedThisRun >= cap) return;
    try {
      const response = await scraperFetch(job.sourceUrl, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } },
        { cacheScope: cacheScopeForDays(DETAIL_CACHE_DAYS), quiet: true });
      if (!response.fromCache) detailsFetchedThisRun += 1;
      if (!response.ok) continue;
      const description = freshteamDescription(await response.text());
      if (description) {
        job.description = description;
        job.descriptionSource = 'job page';
      }
    } catch {
      // The list's teaser stays this run.
    }
  }
}

export async function fetchFreshteamSite(site: FreshteamSite): Promise<NormalizedPortalJob[]> {
  const url = `https://${site.host}/jobs`;
  const response = await scraperFetch(url, { method: 'GET', redirect: 'manual', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } },
    { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const html = await response.text();
  const pageName = freshteamSiteName(html);
  const jobs = parseFreshteamCards(html).map((card) => mapFreshteamCard(site, pageName, card));
  await fetchDetails(jobs);
  return jobs;
}

export async function fetchAllFreshteamJobs(): Promise<ScrapedJob[]> {
  detailsFetchedThisRun = 0;
  return scrapeBoards({
    source: 'Freshteam',
    boards: getSites(),
    describeBoard: (site) => site.host,
    concurrency: Number(process.env.FRESHTEAM_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.FRESHTEAM_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchFreshteamSite,
  });
}
