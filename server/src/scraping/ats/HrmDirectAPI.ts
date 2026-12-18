import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// HRMDirect career sites ({sub}.hrmdirect.com/employment/job-openings.php), now run by ClearCompany: US behavioral-health,
// senior-living, restaurant and construction employers among them. The openings page lists every posting as a table row
// (requisition, title, department, city, state, office...); asked for without a filter it answers with the whole list and
// a redirect to its default office's view, and the whole list is what we read. A posting's own page
// (job-opening.php?req=&req_loc=) gives its description. No robots.txt; ClearCompany's terms are its subscriber agreement
// (terms/SourceTerms.ts), and the career pages link none. Sites: `host|Name` lines in data/ats-discovery/hrmdirect.txt,
// or HRMDIRECT_SITES (which then replaces the list).

const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 500;
// A posting's page is kept 30 days in the HTTP cache, and at most HRMDIRECT_DETAILS_PER_RUN are read from the sites a run;
// a job filled this way keeps its text when a later run doesn't reach its page (ScrapedJobsDb.withPageDescription).
const DETAIL_CACHE_DAYS = 30;
const DEFAULT_DETAILS_PER_RUN = 10_000;
let detailsFetchedThisRun = 0;

export interface HrmDirectSite {
  host: string;
  name: string;
}

export interface HrmDirectRow {
  req: string;
  reqLoc: string;
  title: string;
  /** The row's other cells by their class ("cities", "state", "departments", "offices"...). */
  cells: Record<string, string>;
}

export function parseHrmDirectSiteLine(line: string): HrmDirectSite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  return /^[a-z0-9-]+\.hrmdirect\.com$/i.test(host ?? '') ? { host: host.toLowerCase(), name: nameParts.join('|') } : null;
}

function getSites(): HrmDirectSite[] {
  const parse = (lines: string[]) => lines.map(parseHrmDirectSiteLine).filter((site): site is HrmDirectSite => site !== null);
  const only = parse(parseCsvEnv(process.env.HRMDIRECT_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('hrmdirect'));
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

const ENTITIES: Record<string, string> = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', copy: '©', reg: '®', trade: '™',
  ndash: '–', mdash: '—', lsquo: '‘', rsquo: '’', ldquo: '“', rdquo: '”', hellip: '…',
};

/** Text of an HTML fragment. A character the page's own encoding lost (U+FFFD, mostly dashes and apostrophes) is mended. */
export function cellText(html: string): string {
  return html
    .replace(/<[^>]*>/g, ' ')
    .replace(/&(#?\w+);/g, (whole, name: string) => ENTITIES[name.toLowerCase()] ?? (/^#\d+$/.test(name) ? String.fromCharCode(Number(name.slice(1))) : whole))
    .replace(/ \uFFFD /g, ' - ')
    .replace(/\uFFFD/g, "'")
    .replace(/\s+/g, ' ')
    .trim();
}

const GENERIC_SITE_NAME = /^(?:(?:current |job |open )?(?:career opportunities|careers?|jobs?|openings|positions|employment(?: opportunities)?)|.*\bcareers?)$/i;

/**
 * The site's name as its page gives it: its heading ("Careers At 3LS Inc" -> "3LS Inc"), or, when that is generic
 * ("Current Openings", "Non-Providers Careers"), its footer's copyright line ("© 2026 G&W Electric Co").
 */
export function hrmDirectSiteName(html: string): string {
  const heading = cellText(html.match(/<div class="careersTitle">([\s\S]*?)<\/div>/)?.[1] ?? html.match(/<title>([\s\S]*?)<\/title>/)?.[1] ?? '')
    .replace(/^(?:headquarters\s+)?(?:career opportunities|careers?|jobs|employment(?: opportunities)?)\s*(?:at|with|@|-|and)\s+/i, '')
    .trim();
  if (heading && !GENERIC_SITE_NAME.test(heading)) return heading.replace(/\s+jobs$/i, '');
  return cellText(html.match(/class="footer-copyright"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? '')
    .replace(/©|\(c\)|copyright/gi, '')
    .replace(/\b(?:19|20)\d\d\b/g, '')
    .replace(/all rights reserved\.?/i, '')
    .replace(/^[\s.,-]+|[\s.,-]+$/g, '')
    .trim();
}

/** The openings table's rows: one per posting and location. */
export function parseHrmDirectRows(html: string): HrmDirectRow[] {
  const rows: HrmDirectRow[] = [];
  // Rows start at <tr class="reqitem..." and hold one <td> per column, each classed by its column.
  for (const chunk of html.split(/<tr class="reqitem/).slice(1)) {
    const row = chunk.slice(0, chunk.indexOf('</tr>') >= 0 ? chunk.indexOf('</tr>') : chunk.length);
    const link = row.match(/job-opening\.php\?req=(\d+)&(?:amp;)?req_loc=(\d+)/);
    if (!link) continue;
    const cells: Record<string, string> = {};
    let title = '';
    for (const cell of row.matchAll(/<td[^>]*class="([a-zA-Z]+)[^"]*"[^>]*>([\s\S]*?)(?=<td|$)/g)) {
      const name = cell[1];
      if (name === 'leftBorder' || name === 'rightBorder') continue;
      const text = cellText(cell[2]);
      if (name === 'posTitle') title = text;
      else if (text) cells[name] = text;
    }
    if (title) rows.push({ req: link[1], reqLoc: link[2], title, cells });
  }
  return rows;
}

function employmentType(text: string): string {
  if (/part[\s-]?time|\bPRN\b|per diem/i.test(text)) return 'Part-time';
  if (/temp|seasonal|contract/i.test(text)) return 'Contract';
  if (/intern/i.test(text)) return 'Internship';
  return 'Full-time';
}

export function mapHrmDirectRow(site: HrmDirectSite, pageName: string, row: HrmDirectRow): NormalizedPortalJob {
  const { cells } = row;
  const place = [cells.cities ?? cells.city, cells.state ?? cells.states, cells.country ?? cells.countries].filter(Boolean).join(', ');
  const remote = /remote|work from home/i.test(`${row.title} ${place}`) ? 'Remote' : 'Unknown';
  const department = cells.departments ?? cells.department ?? '';
  const office = cells.offices ?? cells.office ?? '';
  return {
    title: row.title,
    company: site.name || pageName,
    location: place || office || (remote === 'Remote' ? 'Remote' : 'Unknown'),
    remote,
    type: employmentType(`${row.title} ${cells.positionType ?? cells.types ?? ''}`),
    sourceUrl: `https://${site.host}/employment/job-opening.php?req=${row.req}&req_loc=${row.reqLoc}`,
    // Filled from the posting's own page while the run's allowance lasts (fetchDetails).
    description: [department, office].filter(Boolean).join(' · '),
    tags: ['HRMDirect', department].filter(Boolean),
    meta: [...metaPairs('department', department), ...metaPairs('office', office)],
  };
}

/** The "Location:" field of a posting's page ("Nashville, TN"), or ''. */
export function hrmDirectPagePlace(html: string): string {
  const match = html.match(/<td class="viewFieldName"[^>]*>\s*<b>\s*Location:\s*<\/b>\s*<\/td>\s*<td class="viewFieldValue"[^>]*>([\s\S]*?)<\/td>/i);
  return match ? cellText(match[1].replace(/<br\s*\/?>/gi, '; ')).replace(/[;\s]+$/, '') : '';
}

async function fetchDetails(jobs: NormalizedPortalJob[]): Promise<void> {
  const cap = Number(process.env.HRMDIRECT_DETAILS_PER_RUN ?? DEFAULT_DETAILS_PER_RUN);
  for (const job of jobs) {
    if (isScrapeDeadlineReached() || detailsFetchedThisRun >= cap) return;
    try {
      const response = await scraperFetch(job.sourceUrl, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } },
        { cacheScope: cacheScopeForDays(DETAIL_CACHE_DAYS), quiet: true });
      if (!response.fromCache) detailsFetchedThisRun += 1;
      if (!response.ok) continue;
      const html = await response.text();
      const body = html.match(/<div class="jobDesc">([\s\S]*?)<div class=['"](?:applyDivContainer|hrmFooter|welcomeFooter|standAloneSiteFooter)/)?.[1]
        ?? html.match(/<div class="jobDesc">([\s\S]*)/)?.[1] ?? '';
      const description = sanitizeJobDescription(body.replace(/\uFFFD/g, "'"));
      if (description) {
        job.description = description;
        job.descriptionSource = 'job page';
      }
      // Some sites' lists show no city or state (Lake Charles Memorial: department only); the posting's page gives its place.
      const place = hrmDirectPagePlace(html);
      if (place && (job.location === 'Unknown' || !/,/.test(job.location ?? ''))) job.location = place;
    } catch {
      // The list's summary stays this run.
    }
  }
}

export async function fetchHrmDirectSite(site: HrmDirectSite): Promise<NormalizedPortalJob[]> {
  const url = `https://${site.host}/employment/job-openings.php?search=true`;
  // Unfiltered, the page answers 302 to its default office's view, with the whole list in the body: we read that body and
  // don't follow the redirect.
  const response = await scraperFetch(url, { method: 'GET', redirect: 'manual', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } },
    { cacheScope: cacheScopeForDays(1) });
  if (response.status >= 400) throw new HttpStatusError(response.status, url, response.statusText);
  const html = await response.text();
  if (!/class="reqResult"|careersTitle/.test(html)) throw new HttpStatusError(404, url, 'no openings page');
  const pageName = hrmDirectSiteName(html);
  const seen = new Set<string>();
  const jobs = parseHrmDirectRows(html)
    .filter((row) => !seen.has(`${row.req}:${row.reqLoc}`) && seen.add(`${row.req}:${row.reqLoc}`))
    .map((row) => mapHrmDirectRow(site, pageName, row));
  await fetchDetails(jobs);
  return jobs;
}

export async function fetchAllHrmDirectJobs(): Promise<ScrapedJob[]> {
  detailsFetchedThisRun = 0;
  return scrapeBoards({
    source: 'HRMDirect',
    boards: getSites(),
    describeBoard: (site) => site.host,
    concurrency: Number(process.env.HRMDIRECT_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.HRMDIRECT_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchHrmDirectSite,
    // Sister brands' sites list one company's requisitions (five behavioral-health brands share 6,336): the first site's copy is kept.
    duplicateKey: (job) => job.sourceUrl.match(/req=(\d+&req_loc=\d+)/)?.[1] ?? null,
  });
}
