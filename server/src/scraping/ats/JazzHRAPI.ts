import { createHash } from 'node:crypto';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// JazzHR career sites ({company}.applytojob.com): small and mid-size employers of every kind. JazzHR
// publishes a job sitemap for search engines (app.jazz.co/feeds/google/xml/N, listed in its robots.txt)
// naming every open posting; each company's /apply page lists all its postings with title, place and
// department. A company's page is cached against the set of posting ids the sitemap names for it, so
// it is read again only when that set changes.
const SITEMAP_URL = 'http://app.jazz.co/feeds/google/xml/';
const MAX_SITEMAPS = 30;
const DEFAULT_CONCURRENCY = 4;
const DEFAULT_REQUEST_DELAY_MS = 200;

// Standing "send us your resume" postings rather than openings.
const PLACEHOLDER_TITLE = /general (?:resume|application|interest)|resume submission|submit (?:your|a) resume|talent (?:pool|community|network)|future (?:opportunities|openings)|expression of interest/i;

export interface JazzHRCompany {
  subdomain: string;
  jobIds: string[];
}

export interface JazzHRPosting {
  id: string;
  url: string;
  title: string;
  location: string;
  department: string;
}

/** Companies and their posting ids from a sitemap part. */
export function parseJazzHRSitemap(xml: string): Map<string, string[]> {
  const companies = new Map<string, string[]>();
  for (const match of xml.matchAll(/<loc>https?:\/\/([a-z0-9-]+)\.applytojob\.com\/apply\/([A-Za-z0-9]+)\//gi)) {
    const subdomain = match[1].toLowerCase();
    companies.set(subdomain, [...(companies.get(subdomain) ?? []), match[2]]);
  }
  return companies;
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ')
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&amp;/g, '&').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
}

/** The company's name ("X - Career Page") and postings from its /apply page. */
export function parseJazzHRPage(html: string): { company: string; postings: JazzHRPosting[] } {
  const company = text(html.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1]).replace(/\s*-\s*Career Page$/i, '').trim();
  const postings: JazzHRPosting[] = [];
  const seen = new Set<string>();
  for (const block of html.split(/<li class="list-group-item">/).slice(1)) {
    const link = block.match(/<a href="(https?:\/\/[a-z0-9-]+\.applytojob\.com\/apply\/([A-Za-z0-9]+)\/[^"]*)"[^>]*>([\s\S]*?)<\/a>/i);
    if (!link || seen.has(link[2])) continue;
    seen.add(link[2]);
    const title = text(link[3]).replace(/^\*+|\*+$/g, '').trim();
    if (!title || PLACEHOLDER_TITLE.test(title)) continue;
    postings.push({
      id: link[2],
      url: link[1].replace(/&amp;/g, '&').replace(/\?.*$/, ''),
      title,
      location: text(block.match(/fa-map-marker[^>]*><\/i>([\s\S]*?)<\/li>/i)?.[1]),
      department: text(block.match(/fa-sitemap[^>]*><\/i>([\s\S]*?)<\/li>/i)?.[1]),
    });
  }
  return { company, postings };
}

export function mapJazzHRPosting(company: string, posting: JazzHRPosting): NormalizedPortalJob {
  const context = `${posting.title} ${posting.location}`;
  return {
    title: posting.title,
    company: company || 'Employer not named',
    location: posting.location || 'Unknown',
    remote: /\bremote\b/i.test(context) ? 'Remote' : /hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time|\bPT\b/i.test(posting.title) ? 'Part-time' : /\bcontract(?:or)?\b|1099/i.test(posting.title) ? 'Contract' : /intern(?:ship)?\b/i.test(posting.title) ? 'Internship' : 'Full-time',
    sourceUrl: posting.url,
    description: '',
    tags: ['JazzHR'],
    meta: metaPairs('department', posting.department && posting.department !== company ? posting.department : ''),
  };
}

async function fetchText(url: string, cacheScope: string): Promise<string> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(90_000),
    headers: { Accept: 'text/html,application/xml' },
  }, { cacheScope });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return response.text();
}

/** Every company in JazzHR's job sitemap, most postings first. */
async function loadCompanies(): Promise<JazzHRCompany[]> {
  const companies = new Map<string, string[]>();
  for (let part = 0; part < MAX_SITEMAPS; part += 1) {
    let xml: string;
    try {
      xml = await fetchText(`${SITEMAP_URL}${part}`, cacheScopeForDays(1));
    } catch (error) {
      if (part > 0 && error instanceof HttpStatusError && error.status === 404) break;
      throw error;
    }
    const found = parseJazzHRSitemap(xml);
    if (found.size === 0) break;
    for (const [subdomain, ids] of found) companies.set(subdomain, [...(companies.get(subdomain) ?? []), ...ids]);
  }
  return Array.from(companies, ([subdomain, jobIds]) => ({ subdomain, jobIds })).sort((a, b) => b.jobIds.length - a.jobIds.length);
}

async function fetchCompany(entry: JazzHRCompany): Promise<NormalizedPortalJob[]> {
  // The page only changes when the company's postings do.
  const postingSet = createHash('sha1').update([...entry.jobIds].sort().join(',')).digest('hex').slice(0, 16);
  const html = await fetchText(`https://${entry.subdomain}.applytojob.com/apply`, `postings-${postingSet}`);
  const { company, postings } = parseJazzHRPage(html);
  return postings.map((posting) => mapJazzHRPosting(company, posting));
}

export async function fetchAllJazzHRJobs(): Promise<ScrapedJob[]> {
  const only = String(process.env.JAZZHR_COMPANIES ?? '').split(',').map((value) => value.trim().toLowerCase()).filter(Boolean);
  const companies = only.length > 0 ? only.map((subdomain) => ({ subdomain, jobIds: [] })) : await loadCompanies();
  return scrapeBoards({
    source: 'JazzHR',
    boards: companies,
    describeBoard: (entry) => entry.subdomain,
    concurrency: Number(process.env.JAZZHR_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.JAZZHR_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchCompany,
  });
}
