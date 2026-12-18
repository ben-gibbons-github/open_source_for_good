import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// Avature career portals ({tenant}.avature.net/{portal}). A portal's search page lists 6-10 postings
// (title, place, date) and links the next page; the page size is the site's own. Many big Avature
// employers run their portal on their own domain or behind a bot check, so this list is short. More
// sites: `host|portal|name` lines in data/ats-discovery/avature.txt, or AVATURE_SITES (which then
// replaces the list).

export interface AvatureSite {
  host: string;
  portal: string;
  name: string;
}

export const DEFAULT_AVATURE_SITES: AvatureSite[] = [
  { host: 'nva.avature.net', portal: 'careers', name: 'NVA (National Veterinary Associates)' },
  { host: 'maximus.avature.net', portal: 'careers', name: 'Maximus' },
];

const MAX_PAGES = 800;
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 300;
const PAGE_DELAY_MS = 300;

export function parseAvatureSiteLine(line: string): AvatureSite | null {
  const [host, portal, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return host && portal && name ? { host: host.toLowerCase(), portal, name } : null;
}

function getSites(): AvatureSite[] {
  const parse = (lines: string[]) => lines.map(parseAvatureSiteLine).filter((site): site is AvatureSite => site !== null);
  const only = parse(parseCsvEnv(process.env.AVATURE_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_AVATURE_SITES, ...parse(readPlatformDiscoveryLines('avature'))];
  return Array.from(new Map(sites.map((site) => [`${site.host}/${site.portal}`, site])).values());
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"')
    .replace(/&nbsp;|&#160;/g, ' ').replace(/&#8211;|&ndash;/g, '–').replace(/&#8226;|&bull;/g, '•').replace(/&#183;|&middot;/g, '·').replace(/\s+/g, ' ').trim();
}

/** A search page's postings and the link to the next page. */
export function parseAvaturePage(site: AvatureSite, html: string): { jobs: NormalizedPortalJob[]; next: string | null } {
  const jobs: NormalizedPortalJob[] = [];
  // Result cards carry extra modifier classes on some sites ("article--result article--non-toggle"); other sites list
  // results as list items (Delta: <ul class="list list--jobs"><li class="list__item">, title in a div, not an h3).
  for (const block of html.split(/<article class="article article--result(?:\s[^"]*)?"|<li class="list__item">/).slice(1)) {
    // Some sites add the title or id as a query string (Synopsys: /JobDetail/{slug}/18605?businessTitle=...): it isn't kept.
    const link = block.match(/<(?:h3|div)[^>]*>\s*<a[^>]*href="(https?:\/\/[^"]+\/(?:Job|Folder)Detail\/[^"]*\/(\d+))(?:\?[^"]*)?"[^>]*>([\s\S]*?)<\/a>/);
    if (!link) continue;
    const title = text(link[3]);
    if (!title) continue;
    const subtitle = block.match(/(?:article__header__text__subtitle|list__item__text__subtitle)">([\s\S]*?)<\/div>/)?.[1] ?? '';
    // Spans named for what they hold (Synopsys: list-item-jobId, list-item-hireType, list-item-posted) aren't a place.
    const spans = Array.from(subtitle.matchAll(/<span([^>]*)>([\s\S]*?)<\/span>/g), (match) => ({ attrs: match[1], part: text(match[2]) }))
      .filter(({ part }) => part && !/^[•·\s-]*$/.test(part));
    const parts = spans.map(({ part }) => part);
    const posted = parts.find((part) => /^Posted\s/i.test(part))?.replace(/^Posted\s+/i, '');
    const location = spans.find(({ attrs }) => /location/i.test(attrs))?.part
      ?? spans.find(({ attrs, part }) => !/jobId|hireType|posted|workerType|category/i.test(attrs) && !/^Posted\s|^Job ID|^Ref/i.test(part))?.part ?? '';
    const postedMs = Date.parse(String(posted ?? '').replace(/-/g, ' '));
    jobs.push({
      title,
      company: site.name,
      location: location || 'Unknown',
      remote: /remote/i.test(`${title} ${location}`) ? 'Remote' : /hybrid/i.test(`${title} ${location}`) ? 'Hybrid' : 'Unknown',
      type: /part[\s-]?time|\bPT\b|per diem|prn/i.test(title) ? 'Part-time' : 'Full-time',
      sourceUrl: link[1].replace(/&amp;/g, '&'),
      posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
      description: '',
      tags: ['Avature'],
    });
  }
  const next = html.match(/paginationNextLink"[^>]*href="([^"]+)"/)?.[1] ?? html.match(/href="([^"]+)"[^>]*paginationNextLink/)?.[1];
  return { jobs, next: next ? next.replace(/&amp;/g, '&') : null };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(url: string): Promise<string> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { cacheScope: cacheScopeForDays(1) });
  // A 202 with no body is Avature's bot check: treat the site as unavailable, not as empty.
  if (!response.ok || response.status === 202) throw new HttpStatusError(response.status === 202 ? 403 : response.status, url, response.statusText);
  const html = await response.text();
  if (!response.fromCache) await sleep(Number(process.env.AVATURE_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  return html;
}

async function fetchSite(site: AvatureSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let url: string | null = `https://${site.host}/${site.portal}/SearchJobs`;
  const visited = new Set<string>();
  for (let page = 0; url && page < MAX_PAGES && !isScrapeDeadlineReached(); page += 1) {
    if (visited.has(url)) break;
    visited.add(url);
    let html: string;
    try {
      html = await fetchPage(url);
    } catch (error) {
      // The first page decides whether the site works; past it, keep what was read (pages are
      // cached, so the next run picks up from here). Deep pages can answer 406.
      if (page === 0) throw error;
      break;
    }
    const { jobs, next } = parseAvaturePage(site, html);
    const before = byUrl.size;
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    if (jobs.length === 0 || byUrl.size === before) break;
    // Sites that load more results by script have no next link but still page by offset.
    url = next && new URL(next, `https://${site.host}`).host === site.host
      ? new URL(next, `https://${site.host}`).toString()
      : next ? null : `https://${site.host}/${site.portal}/SearchJobs/?jobOffset=${byUrl.size}`;
  }
  return Array.from(byUrl.values());
}

export async function fetchAllAvatureJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Avature',
    boards: getSites(),
    describeBoard: (site) => `${site.host}/${site.portal}`,
    concurrency: Number(process.env.AVATURE_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.AVATURE_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
