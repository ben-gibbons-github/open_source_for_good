import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { cellText } from './HrmDirectAPI.js';

// Homerun career sites ({slug}.homerun.co, Dutch and Belgian employers). Each site publishes its open jobs as an Atom feed
// (feed.homerun.co/{slug}, linked from the career page): title, link, the whole description, department, place, type.
// Homerun's terms are its agreement with "any legal entity that uses our Services" (its customers); robots.txt allows the
// career pages and the feed host has no rules. Sites: `slug|Name` lines in data/ats-discovery/homerun.txt, or
// HOMERUN_SITES (which then replaces the list).

const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 500;

export interface HomerunSite {
  slug: string;
  name: string;
}

export function parseHomerunSiteLine(line: string): HomerunSite | null {
  const [slug, ...nameParts] = line.split('|').map((part) => part.trim());
  return /^[a-z0-9][a-z0-9-]*$/i.test(slug ?? '') ? { slug: slug.toLowerCase(), name: nameParts.join('|') } : null;
}

function getSites(): HomerunSite[] {
  const parse = (lines: string[]) => lines.map(parseHomerunSiteLine).filter((site): site is HomerunSite => site !== null);
  const only = parse(parseCsvEnv(process.env.HOMERUN_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('homerun'));
  return Array.from(new Map(sites.map((site) => [site.slug, site])).values());
}

function tag(xml: string, name: string): string {
  const match = xml.match(new RegExp(`<${name}\\b[^>]*>([\\s\\S]*?)</${name}>`));
  if (!match) return '';
  const cdata = match[1].match(/^\s*<!\[CDATA\[([\s\S]*?)\]\]>\s*$/);
  return cdata ? cdata[1] : match[1];
}

/** The name inside a <tag><name>...</name></tag> block. */
function namedTag(xml: string, name: string): string {
  return cellText(tag(tag(xml, name), 'name'));
}

function employmentType(text: string): string {
  if (/part/i.test(text)) return 'Part-time';
  if (/intern|stage/i.test(text)) return 'Internship';
  if (/freelanc|contract|tijdelijk|temporary/i.test(text)) return 'Contract';
  return 'Full-time';
}

export function parseHomerunFeed(site: HomerunSite, xml: string): NormalizedPortalJob[] {
  const feedName = cellText(xml.match(/<title type="text">([\s\S]*?)<\/title>/)?.[1] ?? '');
  const jobs: NormalizedPortalJob[] = [];
  for (const match of xml.matchAll(/<entry>([\s\S]*?)<\/entry>/g)) {
    const entry = match[1];
    const title = cellText(tag(entry, 'title'));
    const link = entry.match(/<link rel="alternate"[^>]*href="([^"]+)"/)?.[1] ?? '';
    if (!title || !/^https:\/\//.test(link)) continue;
    const place = namedTag(entry, 'location');
    const department = namedTag(entry, 'department');
    const type = namedTag(entry, 'type');
    const salary = cellText(tag(entry, 'salary_indication'));
    const updated = Date.parse(cellText(tag(entry, 'updated')).replace(' ', 'T') + 'Z');
    const remote = /remote|thuis|op afstand/i.test(`${place} ${title}`) ? 'Remote' : 'Unknown';
    jobs.push({
      title,
      company: site.name || cellText(tag(tag(entry, 'author'), 'name')) || feedName,
      location: place || (remote === 'Remote' ? 'Remote' : 'Unknown'),
      remote,
      type: employmentType(type),
      sourceUrl: link,
      posted: Number.isFinite(updated) ? new Date(updated).toISOString() : undefined,
      description: sanitizeJobDescription(tag(entry, 'description') || tag(entry, 'content')),
      ...(salary && !/^n\/?a$/i.test(salary) ? postedSalaryFromText(salary, place) : {}),
      tags: ['Homerun', department].filter(Boolean),
      meta: metaPairs('department', department),
    });
  }
  return jobs;
}

export async function fetchHomerunSite(site: HomerunSite): Promise<NormalizedPortalJob[]> {
  const url = `https://feed.homerun.co/${encodeURIComponent(site.slug)}`;
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'application/atom+xml, application/xml' } },
    { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return parseHomerunFeed(site, await response.text());
}

export async function fetchAllHomerunJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Homerun',
    boards: getSites(),
    describeBoard: (site) => site.slug,
    concurrency: Number(process.env.HOMERUN_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.HOMERUN_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchHomerunSite,
  });
}
