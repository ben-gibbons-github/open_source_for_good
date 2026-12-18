import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { metaPairs } from '../core/JobMetaTags.js';

// PageUp career sites (careers.pageuppeople.com/{client}/{portal}/{language}/listing/): universities,
// hospitals and councils in the US, UK, Australia and New Zealand. The listing pages 100 postings at a
// time with title, place, closing date and a one-paragraph summary, and show a "More Jobs" button while
// more remain. Internal "ci" portals are off-limits in robots.txt. More sites: `client/portal/language`
// or `client/portal/language|name` lines in data/ats-discovery/pageup.txt, or PAGEUP_SITES (which
// then replaces the list).
const BASE_URL = 'https://careers.pageuppeople.com/';
const PAGE_ITEMS = 100;
const MAX_PAGES = 100;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 300;

export const DEFAULT_PAGEUP_SITES = ['873/cw/en-us', '865/cw/en-us'];

export interface PageUpSite {
  /** "873/cw/en-us": client id, portal, language. */
  path: string;
  name?: string;
}

export function parsePageUpSiteLine(line: string): PageUpSite | null {
  const [path, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  const match = String(path ?? '').toLowerCase().match(/^(\d+)\/([a-z]+)\/([a-z]{2}(?:-[a-z]{2})?)\/?$/);
  // Internal candidate portals ("ci") are disallowed in robots.txt; "...uat" portals are test copies.
  if (!match || /^(?:ci|uatinternal|testint|staging|[a-z]*uat)$/.test(match[2])) return null;
  return { path: `${match[1]}/${match[2]}/${match[3]}`, ...(name ? { name } : {}) };
}

function getSites(): PageUpSite[] {
  const parse = (lines: string[]) => lines.map(parsePageUpSiteLine).filter((site): site is PageUpSite => site !== null);
  const only = parse(parseCsvEnv(process.env.PAGEUP_SITES));
  const sites = only.length > 0 ? only : [...parse(DEFAULT_PAGEUP_SITES), ...parse(readPlatformDiscoveryLines('pageup'))];
  return Array.from(new Map(sites.map((site) => [site.path, site])).values());
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ')
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&#x([0-9a-f]+);/gi, (_, code: string) => String.fromCodePoint(parseInt(code, 16)))
    .replace(/&amp;/g, '&').replace(/&apos;|&rsquo;/g, "'").replace(/&quot;/g, '"').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
}

const COUNTRY_BY_REGION: Record<string, string> = {
  us: 'United States', au: 'Australia', gb: 'United Kingdom', uk: 'United Kingdom', nz: 'New Zealand', ca: 'Canada',
  ie: 'Ireland', sg: 'Singapore', za: 'South Africa', hk: 'Hong Kong',
};

/** The country a portal's language names ("873/cw/en-us" -> United States), for places given as a bare city. */
export function pageUpCountry(path: string): string {
  return COUNTRY_BY_REGION[path.split('/')[2]?.split('-')[1] ?? ''] ?? '';
}

/** The employer a site is for: its logo's alt text, else its title without "Careers". */
export function pageUpEmployerName(html: string): string {
  const logo = text(html.match(/<img[^>]*logo[^>]*alt="([^"]{3,120})"/i)?.[1] ?? html.match(/<img[^>]*alt="([^"]{3,120})"[^>]*logo/i)?.[1]);
  if (logo && !/^(?:logo|home|careers?)$/i.test(logo)) return logo.replace(/\s+logo$/i, '');
  const title = text(html.match(/property="og:title"[^>]*content="([^"]+)"/i)?.[1] ?? html.match(/<title>([\s\S]*?)<\/title>/i)?.[1]);
  return title.split(/\s+[|–-]\s+/)[0].replace(/\b(?:careers?|jobs?)\b(?:\s+at\b)?/gi, '').replace(/\s+/g, ' ').trim();
}

export interface PageUpPosting {
  id: string;
  path: string;
  title: string;
  location: string;
  closes?: string;
  summary: string;
}

/** A listing page's postings (each link appears once per posting; repeats are dropped). */
export function parsePageUpListing(html: string): PageUpPosting[] {
  const matches = Array.from(html.matchAll(/<a class="job-link"[^>]*href="(\/\d+\/[a-z]+\/[a-z-]+\/job\/(\d+)\/[^"]*)"[^>]*>([\s\S]*?)<\/a>/gi));
  const postings: PageUpPosting[] = [];
  const seen = new Set<string>();
  matches.forEach((match, position) => {
    const id = match[2];
    const title = text(match[3]);
    if (!title || seen.has(id)) return;
    seen.add(id);
    const start = match.index ?? 0;
    const block = html.slice(start, matches[position + 1]?.index ?? start + 6_000);
    const closes = block.match(/<time datetime="([^"]+)"/i)?.[1];
    postings.push({
      id,
      path: match[1].replace(/&amp;/g, '&'),
      title,
      location: text(block.match(/<span class="location">([\s\S]*?)<\/span>/i)?.[1]),
      ...(closes ? { closes } : {}),
      summary: text(block.match(/<tr class="summary">\s*<td[^>]*>([\s\S]*?)<\/td>/i)?.[1]),
    });
  });
  return postings;
}

export function pageUpHasMore(html: string): boolean {
  return /class="more-link[^"]*"[^>]*style="display:\s*block/i.test(html);
}

export function mapPageUpPosting(company: string, posting: PageUpPosting, country = ''): NormalizedPortalJob {
  const context = `${posting.title} ${posting.location}`;
  const place = posting.location && country && !posting.location.includes(',') && !posting.location.includes(country)
    ? `${posting.location}, ${country}` : posting.location;
  return {
    title: posting.title,
    company,
    location: place || country || 'Unknown',
    remote: /\bremote\b/i.test(context) && !/partial remote|hybrid/i.test(context) ? 'Remote' : /partial remote|hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time|casual|sessional|fixed[\s-]term|temporary/i.test(posting.title) ? 'Part-time' : 'Full-time',
    sourceUrl: `${BASE_URL.replace(/\/$/, '')}${posting.path}`,
    description: posting.summary,
    tags: ['PageUp'],
    meta: metaPairs('closing', /^\d{4}-\d{2}-\d{2}/.test(posting.closes ?? '') ? posting.closes?.slice(0, 10) : ''),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** `claimed`: "client:job" ids already taken this run (a client's brand portals can list the same postings). */
async function fetchSite(site: PageUpSite, claimed: Set<string>): Promise<NormalizedPortalJob[]> {
  const byId = new Map<string, PageUpPosting>();
  let company = site.name ?? '';
  for (let page = 1; page <= MAX_PAGES && !(page > 1 && isScrapeDeadlineReached()); page += 1) {
    const url = `${BASE_URL}${site.path}/listing/?page=${page}&page-items=${PAGE_ITEMS}`;
    const response = await scraperFetch(url, {
      method: 'GET',
      signal: AbortSignal.timeout(90_000),
      headers: { Accept: 'text/html' },
    // Newest first, so pages shift daily.
    }, { cacheScope: cacheScopeForDays(1) });
    if (!response.ok) {
      if (page === 1) throw new HttpStatusError(response.status, url, response.statusText);
      break;
    }
    const html = await response.text();
    if (!company) company = pageUpEmployerName(html);
    const postings = parsePageUpListing(html);
    const before = byId.size;
    for (const posting of postings) byId.set(posting.id, posting);
    if (!pageUpHasMore(html) || postings.length === 0 || byId.size === before) break;
    if (!response.fromCache) await sleep(Number(process.env.PAGEUP_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  }
  const country = pageUpCountry(site.path);
  // Keyed by the client in the posting's own link: one portal can list another's postings (Linfox NZ -> AU).
  const key = (posting: PageUpPosting) => `${posting.path.split('/')[1]}:${posting.id}`;
  const postings = Array.from(byId.values()).filter((posting) => !claimed.has(key(posting)));
  for (const posting of postings) claimed.add(key(posting));
  return postings.map((posting) => mapPageUpPosting(company || 'Employer not named', posting, country));
}

/** A portal's first listing page (and whether more follow), for `boards -- check pageup`. */
export async function fetchPageUpFirstPage(path: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const url = `${BASE_URL}${path}/listing/?page=1&page-items=${PAGE_ITEMS}`;
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(90_000), headers: { Accept: 'text/html' } },
    { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const html = await response.text();
  const company = name || pageUpEmployerName(html) || 'Employer not named';
  const jobs = parsePageUpListing(html).map((posting) => mapPageUpPosting(company, posting, pageUpCountry(path)));
  return { jobs, total: pageUpHasMore(html) ? jobs.length * 2 : jobs.length };
}

export async function fetchAllPageUpJobs(): Promise<ScrapedJob[]> {
  const claimed = new Set<string>();
  return scrapeBoards({
    source: 'PageUp',
    boards: getSites(),
    describeBoard: (site) => site.path,
    concurrency: Number(process.env.PAGEUP_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.PAGEUP_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (site) => fetchSite(site, claimed),
  });
}
