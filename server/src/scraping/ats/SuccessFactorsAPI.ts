import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// SAP SuccessFactors career sites ("Recruiting Marketing": jobs.{company}.com, *.jobs2web.com) run
// hiring for utilities, food makers, energy, logistics, schools and states. The classic portal
// (career*.successfactors.com) disallows crawling; these sites allow it. Their search lists 25
// postings per page (/search/?q=&startrow=N) in one of two layouts (table rows or tiles) with title,
// place and date; descriptions would take a request per posting. More sites: `host|name` lines in
// data/ats-discovery/successfactors.txt, or SUCCESSFACTORS_SITES (which then replaces the list).

export interface SuccessFactorsSite {
  host: string;
  name: string;
}

export const DEFAULT_SUCCESSFACTORS_SITES: SuccessFactorsSite[] = [
  { host: 'careers.underarmour.com', name: 'Under Armour' },
  { host: 'jobs.inglescareers.com', name: 'Ingles Markets' },
  { host: 'careers.aflac.com', name: 'Aflac' },
  { host: 'jobs.newyorklife.com', name: 'New York Life' },
  { host: 'jobs.xpo.com', name: 'XPO' },
  { host: 'careers.jetblue.com', name: 'JetBlue' },
  { host: 'jobs.nscorp.com', name: 'Norfolk Southern' },
  { host: 'careers.pge.com', name: 'PG&E' },
  { host: 'careers.dominionenergy.com', name: 'Dominion Energy' },
  { host: 'jobs.nexteraenergy.com', name: 'NextEra Energy' },
  { host: 'careers.consumersenergy.com', name: 'Consumers Energy' },
  { host: 'careers.dteenergy.com', name: 'DTE Energy' },
  { host: 'careers.pacificorp.com', name: 'PacifiCorp' },
  { host: 'jobs.pse.com', name: 'Puget Sound Energy' },
  { host: 'jobs.exxonmobil.com', name: 'ExxonMobil' },
  { host: 'jobs.halliburton.com', name: 'Halliburton' },
  { host: 'jobs.cargill.com', name: 'Cargill' },
  { host: 'careers.centerpointenergy.com', name: 'CenterPoint Energy' },
  { host: 'careers.aps.com', name: 'APS' },
  { host: 'careers.thehersheycompany.com', name: 'The Hershey Company' },
  { host: 'careers.mccormick.com', name: 'McCormick' },
  { host: 'careers.flowersfoods.com', name: 'Flowers Foods' },
  { host: 'jobs.molsoncoors.com', name: 'Molson Coors' },
  { host: 'jobs.paccar.com', name: 'PACCAR' },
  { host: 'careers.lyondellbasell.com', name: 'LyondellBasell' },
  { host: 'careers.mohawkind.com', name: 'Mohawk Industries' },
  { host: 'careers.leggett.com', name: 'Leggett & Platt' },
  { host: 'jobs.nucor.com', name: 'Nucor' },
  { host: 'jobs.harley-davidson.com', name: 'Harley-Davidson' },
  { host: 'careers.duke.edu', name: 'Duke University' },
  { host: 'careers.anz.com', name: 'ANZ' },
  { host: 'jobs.fultonschools.org', name: 'Fulton County Schools' },
  { host: 'illinois.jobs2web.com', name: 'State of Illinois' },
  { host: 'workforindiana.in.gov', name: 'State of Indiana' },
];

const PAGE_SIZE = 25;
const MAX_PAGES = 400;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 250;

export function parseSuccessFactorsSiteLine(line: string): SuccessFactorsSite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return host && name ? { host: host.toLowerCase(), name } : null;
}

function getSites(): SuccessFactorsSite[] {
  const parse = (lines: string[]) => lines.map(parseSuccessFactorsSiteLine).filter((site): site is SuccessFactorsSite => site !== null);
  const only = parse(parseCsvEnv(process.env.SUCCESSFACTORS_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_SUCCESSFACTORS_SITES, ...parse(readPlatformDiscoveryLines('successfactors'))];
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
}

/** A search page's postings, from either layout. */
export function parseSuccessFactorsPage(site: SuccessFactorsSite, html: string): NormalizedPortalJob[] {
  const starts: Array<{ id: string; index: number }> = [];
  const seen = new Set<string>();
  for (const match of html.matchAll(/href="\/job\/[^"]+\/(\d+)\/"/g)) {
    if (seen.has(match[1])) continue;
    seen.add(match[1]);
    starts.push({ id: match[1], index: match.index ?? 0 });
  }
  const jobs: NormalizedPortalJob[] = [];
  starts.forEach(({ id, index }, position) => {
    const block = html.slice(index, starts[position + 1]?.index ?? index + 6_000);
    const path = block.match(/^href="(\/job\/[^"]+\/\d+\/)"/)?.[1];
    const title = text(block.match(/^href="[^"]+"[^>]*>([\s\S]*?)<\/a>/)?.[1]);
    // "TALLAHASSEE, FL, US, 32301 +13 more…": the first place is enough.
    const location = text(block.match(/desktop-section-location-value">([\s\S]*?)<\/div>/)?.[1] ?? block.match(/class="jobLocation">([\s\S]*?)<\/span>/)?.[1])
      .replace(/\s*\+\s*\d+\s+more\b.*$/i, '');
    const date = text(block.match(/desktop-section-date-value">([\s\S]*?)<\/div>/)?.[1] ?? block.match(/class="jobDate[^"]*">([\s\S]*?)<\/span>/)?.[1]);
    if (!path || !title) return;
    const postedMs = Date.parse(date);
    jobs.push({
      title,
      company: site.name,
      location: location || 'Unknown',
      remote: /remote/i.test(`${title} ${location}`) ? 'Remote' : /hybrid/i.test(`${title} ${location}`) ? 'Hybrid' : 'Unknown',
      type: /part[\s-]?time/i.test(title) ? 'Part-time' : 'Full-time',
      // The href as a browser reads it: "&amp;" in the HTML is "&" in the link.
      sourceUrl: `https://${site.host}${path.replace(/&amp;/g, '&')}`,
      posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
      description: '',
      tags: ['SuccessFactors', id],
    });
  });
  return jobs;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchSite(site: SuccessFactorsSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  for (let page = 0; page < MAX_PAGES && !(page > 0 && isScrapeDeadlineReached()); page += 1) {
    const url = `https://${site.host}/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=${page * PAGE_SIZE}`;
    const response = await scraperFetch(url, {
      method: 'GET',
      signal: AbortSignal.timeout(60_000),
      headers: { Accept: 'text/html' },
    // Newest first, so pages shift daily.
    }, { cacheScope: cacheScopeForDays(1) });
    if (!response.ok) {
      if (page === 0) throw new HttpStatusError(response.status, url, response.statusText);
      break;
    }
    const jobs = parseSuccessFactorsPage(site, await response.text());
    const before = byUrl.size;
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    if (jobs.length < PAGE_SIZE || byUrl.size === before) break;
    if (!response.fromCache) await sleep(Number(process.env.SUCCESSFACTORS_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  }
  return Array.from(byUrl.values());
}

/**
 * A site's first search page and the total it states ("Results 1 – 25 of 1,234"), for `boards -- check successfactors`.
 * `host` is the site's host (or a URL on it).
 */
export async function fetchSuccessFactorsFirstPage(host: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const site = { host: host.replace(/^https?:\/\//i, '').split('/')[0].toLowerCase(), name: name || host };
  const url = `https://${site.host}/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0`;
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } },
    { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const html = await response.text();
  const jobs = parseSuccessFactorsPage(site, html);
  const stated = Number(text(html.match(/paginationLabel[^>]*>([\s\S]*?)<\/span>/)?.[1]).match(/of\s+([\d,]+)/i)?.[1]?.replace(/,/g, '') ?? NaN);
  return { jobs, total: Number.isFinite(stated) ? Math.max(stated, jobs.length) : jobs.length };
}

export async function fetchAllSuccessFactorsJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'SuccessFactors',
    boards: getSites(),
    describeBoard: (site) => site.host,
    concurrency: Number(process.env.SUCCESSFACTORS_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.SUCCESSFACTORS_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
