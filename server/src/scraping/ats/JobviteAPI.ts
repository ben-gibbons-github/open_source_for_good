import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { metaPairs } from '../core/JobMetaTags.js';

// Jobvite career sites (jobs.jobvite.com/{company}): mid-size employers in healthcare, hospitality,
// retail and logistics. The search pages list 50 postings each ("1-50 of 631") with title and place;
// the /jobs overview groups a subset of them under category headings, which become meta tags.
// Descriptions would take a request per posting. An unknown company redirects to Jobvite's support
// page. More companies: `slug` or `slug|name` lines in data/ats-discovery/jobvite.txt, or
// JOBVITE_COMPANIES (which then replaces the list).
const BASE_URL = 'https://jobs.jobvite.com/';
const PAGE_SIZE = 50;
const MAX_PAGES = 200;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 250;

export const DEFAULT_JOBVITE_COMPANIES = [
  'vail-resorts', 'washingtonhospital', 'nashvillegeneralhospital', 'ayrwellness', 'uniqloca', 'hackbarthdelivery', 'uplight', 'egnyte',
];

export interface JobviteCompany {
  slug: string;
  name?: string;
}

export function parseJobviteCompanyLine(line: string): JobviteCompany | null {
  const [slug, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9][a-z0-9_.-]*$/i.test(slug ?? '') ? { slug: slug.toLowerCase(), ...(name ? { name } : {}) } : null;
}

function getCompanies(): JobviteCompany[] {
  const parse = (lines: string[]) => lines.map(parseJobviteCompanyLine).filter((company): company is JobviteCompany => company !== null);
  const only = parse(parseCsvEnv(process.env.JOBVITE_COMPANIES));
  const companies = only.length > 0 ? only : [...DEFAULT_JOBVITE_COMPANIES.map((slug) => ({ slug })), ...parse(readPlatformDiscoveryLines('jobvite'))];
  return Array.from(new Map(companies.map((company) => [company.slug, company])).values());
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#39;|&#039;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
}

/** "keystone, US-CO" -> "keystone, CO, US"; other places as written. */
export function jobviteLocation(raw: string): string {
  return text(raw).replace(/\b(US|CA|AU)-([A-Z]{2,3})\b/g, '$2, $1').replace(/\s*,\s*/g, ', ').replace(/^,\s*|,\s*$/g, '');
}

/** The employer a page is for: "Vail Resorts Careers" -> "Vail Resorts". */
export function jobviteCompanyName(html: string): string {
  return text(html.match(/<title>([\s\S]*?)<\/title>/i)?.[1]).replace(/\s*[-|:]?\s*(?:careers?|jobs?)(?:\s+(?:page|site))?$/i, '').trim();
}

export interface JobvitePosting {
  id: string;
  title: string;
  location: string;
  category?: string;
}

/** A search or overview page's postings, with the category heading each sits under (overview only). */
export function parseJobvitePage(slug: string, html: string): JobvitePosting[] {
  const escaped = slug.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const anchor = new RegExp(`href="/${escaped}/job/([A-Za-z0-9]+)"[^>]*>([\\s\\S]*?)</a>`, 'gi');
  const headings = Array.from(html.matchAll(/<h3[^>]*>([\s\S]*?)<\/h3>/gi)).map((match) => ({ index: match.index ?? 0, name: text(match[1]) }));
  // Some sites wrap the whole row (name and place) in the link.
  const titleOf = (inner: string) => text(inner.match(/class="[^"]*\bjv-job-list-name\b[^"]*"[^>]*>([\s\S]*?)<\/(?:div|span|td)>/i)?.[1] ?? inner);
  // A posting's first link carries its title; later ones ("Apply Now") repeat it.
  const seen = new Set<string>();
  const firsts = Array.from(html.matchAll(anchor)).filter((match) => {
    const title = titleOf(match[2]);
    if (seen.has(match[1]) || !title || /^apply(?: now)?$/i.test(title)) return false;
    seen.add(match[1]);
    return true;
  });
  return firsts.map((match, position) => {
    const start = match.index ?? 0;
    const block = html.slice(start, firsts[position + 1]?.index ?? start + 4_000);
    const cell = text(block.match(/class="[^"]*\bjv-job-list-location\b[^"]*"[^>]*>([\s\S]*?)<\/(?:td|div|li|p)>/i)?.[1] ?? '');
    // Some sites put the place in a plain span under the title and only a button in the location cell.
    const place = cell && !/^apply(?: now)?$/i.test(cell) ? cell : text(block.match(/<\/a>\s*<span>([\s\S]*?)<\/span>/i)?.[1] ?? '');
    const category = text(block.match(/class="jv-job-list-category"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? '')
      || headings.filter((heading) => heading.index < start).at(-1)?.name;
    return { id: match[1], title: titleOf(match[2]), location: jobviteLocation(place), ...(category ? { category } : {}) };
  });
}

/** "1-50 of 631" on a search page; null when the page has no pager (everything fits on one page). */
export function jobviteTotal(html: string): number | null {
  const match = html.match(/jv-pagination-text"[^>]*>\s*[\d,]+\s*-\s*[\d,]+\s+of\s+([\d,]+)/i);
  return match ? Number(match[1].replace(/,/g, '')) : null;
}

/** The place most of a company's postings share (a single-site hospital), for postings that name none. */
export function jobviteDominantLocation(postings: readonly JobvitePosting[]): string {
  const counts = new Map<string, number>();
  for (const posting of postings) if (posting.location) counts.set(posting.location, (counts.get(posting.location) ?? 0) + 1);
  const located = Array.from(counts.values()).reduce((sum, count) => sum + count, 0);
  const [place, count] = Array.from(counts.entries()).sort((a, b) => b[1] - a[1])[0] ?? ['', 0];
  return located >= 3 && count / located >= 0.8 ? place : '';
}

export function mapJobvitePosting(slug: string, company: string, posting: JobvitePosting): NormalizedPortalJob {
  const context = `${posting.title} ${posting.location}`;
  return {
    title: posting.title,
    company,
    location: posting.location || 'Unknown',
    remote: /remote/i.test(context) ? 'Remote' : /hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time|per diem|\bprn\b|seasonal/i.test(posting.title) ? 'Part-time' : 'Full-time',
    sourceUrl: `${BASE_URL}${slug}/job/${posting.id}`,
    description: '',
    tags: ['Jobvite'],
    meta: metaPairs('category', posting.category ?? ''),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function getPage(url: string): Promise<{ html: string; fromCache: boolean }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    // An unknown company redirects to jobvite.com's support page: read that as "not found".
    redirect: 'manual',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (response.status >= 300 && response.status < 400) throw new HttpStatusError(404, url, 'redirected (unknown company)');
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return { html: await response.text(), fromCache: Boolean(response.fromCache) };
}

/** `claimed`: posting ids already taken this run (a company's language or alias boards list the same postings). */
async function fetchCompany(entry: JobviteCompany, claimed: Set<string>): Promise<NormalizedPortalJob[]> {
  const overview = await getPage(`${BASE_URL}${entry.slug}/jobs`);
  const company = entry.name || jobviteCompanyName(overview.html) || entry.slug;
  const byId = new Map<string, JobvitePosting>(parseJobvitePage(entry.slug, overview.html).map((posting) => [posting.id, posting]));
  const categories = new Map(Array.from(byId.values()).filter((posting) => posting.category).map((posting) => [posting.id, posting.category]));
  let total = Infinity;
  for (let page = 0; page < MAX_PAGES && page * PAGE_SIZE < total && !isScrapeDeadlineReached(); page += 1) {
    if (!overview.fromCache || page > 0) await sleep(Number(process.env.JOBVITE_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
    let result: { html: string; fromCache: boolean };
    try {
      result = await getPage(`${BASE_URL}${entry.slug}/search?p=${page}`);
    } catch (error) {
      // Keep what the overview and earlier pages gave.
      if (page === 0 && byId.size === 0) throw error;
      break;
    }
    const postings = parseJobvitePage(entry.slug, result.html);
    total = jobviteTotal(result.html) ?? postings.length;
    const before = byId.size;
    for (const posting of postings) byId.set(posting.id, { ...posting, category: categories.get(posting.id) ?? posting.category });
    if (postings.length === 0 || (page > 0 && byId.size === before)) break;
  }
  const postings = Array.from(byId.values()).filter((posting) => !claimed.has(posting.id));
  for (const posting of postings) claimed.add(posting.id);
  const fallbackLocation = jobviteDominantLocation(postings);
  return postings.map((posting) => mapJobvitePosting(entry.slug, company, { ...posting, location: posting.location || fallbackLocation }));
}

export async function fetchAllJobviteJobs(): Promise<ScrapedJob[]> {
  const claimed = new Set<string>();
  return scrapeBoards({
    source: 'Jobvite',
    boards: getCompanies(),
    describeBoard: (entry) => entry.slug,
    concurrency: Number(process.env.JOBVITE_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.JOBVITE_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (entry) => fetchCompany(entry, claimed),
  });
}
