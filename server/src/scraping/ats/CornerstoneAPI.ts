import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// Cornerstone OnDemand career sites ({tenant}.csod.com/ux/ats/careersite/{id}/home?c={tenant}): large
// employers, hospitals, utilities and councils. The site's page hands every visitor an anonymous token
// and names its regional API; the API's job search (POST {cloud}rec-job-search/external/jobs) pages
// through the site's postings, 200 at a time, with places and the full description. The career-site
// host asks for 10 seconds between requests (robots.txt Crawl-delay; scraperFetch spaces them), so a
// tenant's sites are opened one after another. Sites: `tenant|siteId|name` lines in
// data/ats-discovery/cornerstone.txt, or CORNERSTONE_SITES (which then replaces the list).
const PAGE_SIZE = 200;
const MAX_PAGES = 100;
const DEFAULT_CONCURRENCY = 3;

export interface CornerstoneSite {
  tenant: string;
  siteId: string;
  name: string;
}

interface CornerstoneContext {
  token?: string;
  cultureID?: number;
  cultureName?: string;
  endpoints?: { cloud?: string };
}

interface Requisition {
  requisitionId?: number;
  displayJobTitle?: string;
  postingEffectiveDate?: string;
  externalDescription?: string;
  locations?: Array<{ city?: string; state?: string; country?: string }>;
}

export function parseCornerstoneSiteLine(line: string): CornerstoneSite | null {
  const [tenant, siteId, ...nameParts] = line.split('|').map((part) => part.trim());
  if (!/^[a-z0-9-]+$/i.test(tenant ?? '') || !/^\d+$/.test(siteId ?? '')) return null;
  return { tenant: tenant.toLowerCase(), siteId, name: nameParts.join('|') || prettifyCompanySlug(tenant) };
}

function getSites(): CornerstoneSite[] {
  const parse = (lines: string[]) => lines.map(parseCornerstoneSiteLine).filter((site): site is CornerstoneSite => site !== null);
  const only = parse(parseCsvEnv(process.env.CORNERSTONE_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('cornerstone'));
  return Array.from(new Map(sites.map((site) => [`${site.tenant}/${site.siteId}`, site])).values());
}

/** The page's context object: token, regional API and culture. */
export function parseCornerstoneContext(html: string): CornerstoneContext | null {
  const match = html.match(/csod\.context\s*=\s*(\{[\s\S]*?\});\s*<\/script>/) ?? html.match(/csod\.context\s*=\s*(\{[\s\S]*?\})\s*;/);
  if (!match) return null;
  try {
    const context = JSON.parse(match[1]) as CornerstoneContext;
    return context.token && context.endpoints?.cloud ? context : null;
  } catch {
    return null;
  }
}

/** "28/09/2026" (day first outside en-US) or "09/28/2026" (en-US). */
export function parseCornerstoneDate(value: string | undefined, cultureName: string | undefined): string | undefined {
  const [a, b, year] = String(value ?? '').split(/[/.-]/).map(Number);
  if (!year || !a || !b) return undefined;
  const [month, day] = /^en-US$/i.test(cultureName ?? '') ? [a, b] : [b, a];
  const ms = Date.UTC(year, month - 1, day);
  return Number.isFinite(ms) ? new Date(ms).toISOString() : undefined;
}

export function mapCornerstoneRequisition(site: CornerstoneSite, cultureName: string | undefined, requisition: Requisition): NormalizedPortalJob | null {
  const title = String(requisition.displayJobTitle ?? '').trim();
  if (!title || !requisition.requisitionId) return null;
  const places = Array.from(new Set((requisition.locations ?? [])
    .map((place) => [place.city, place.state, place.country].map((part) => String(part ?? '').trim()).filter(Boolean).join(', '))
    .filter(Boolean)));
  const context = `${title} ${places.join(' ')}`;
  return {
    title,
    company: site.name,
    location: places.slice(0, 3).join('; ') || 'Unknown',
    remote: /\bremote\b/i.test(context) ? 'Remote' : /hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time|\bPT\b|per diem|\bprn\b/i.test(title) ? 'Part-time' : /temporary|seasonal/i.test(title) ? 'Temporary' : 'Full-time',
    sourceUrl: `https://${site.tenant}.csod.com/ux/ats/careersite/${site.siteId}/home/requisition/${requisition.requisitionId}?c=${site.tenant}`,
    posted: parseCornerstoneDate(requisition.postingEffectiveDate, cultureName),
    description: String(requisition.externalDescription ?? ''),
    tags: ['Cornerstone'],
  };
}

async function openSite(site: CornerstoneSite): Promise<CornerstoneContext> {
  const url = `https://${site.tenant}.csod.com/ux/ats/careersite/${site.siteId}/home?c=${site.tenant}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  // Each visit hands out a fresh token.
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const context = parseCornerstoneContext(new TextDecoder().decode(await readBodyWithin(response, 60_000)));
  if (!context) throw new HttpStatusError(404, url, 'no career site here');
  return context;
}

async function searchPage(site: CornerstoneSite, context: CornerstoneContext, pageNumber: number): Promise<{ requisitions: Requisition[]; total: number }> {
  const url = `${context.endpoints?.cloud}rec-job-search/external/jobs`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json', 'Content-Type': 'application/json', Authorization: `Bearer ${context.token}` },
    body: JSON.stringify({
      careerSiteId: Number(site.siteId), careerSitePageId: Number(site.siteId), pageNumber, pageSize: PAGE_SIZE,
      cultureId: context.cultureID ?? 1, searchText: '', cultureName: context.cultureName ?? 'en-US', states: [], countryCodes: [], cities: [],
      placeID: '', radius: null, postingsWithinDays: null, customFieldCheckboxKeys: [], customFieldDropdowns: [], customFieldRadios: [],
    }),
  // Tied to this visit's token.
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = JSON.parse(new TextDecoder().decode(await readBodyWithin(response, 60_000))) as { data?: { totalCount?: number; requisitions?: Requisition[] } };
  return { requisitions: data.data?.requisitions ?? [], total: Number(data.data?.totalCount ?? 0) };
}

/** A site's first page of postings and the total it reports, for the board checks (BoardValidation.ts). */
export async function fetchCornerstoneFirstPage(site: CornerstoneSite): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const context = await openSite(site);
  const result = await searchPage(site, context, 1);
  const jobs = result.requisitions.map((requisition) => mapCornerstoneRequisition(site, context.cultureName, requisition))
    .filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: result.total };
}

async function fetchTenant(sites: CornerstoneSite[]): Promise<NormalizedPortalJob[]> {
  const jobs: NormalizedPortalJob[] = [];
  for (const site of sites) {
    const context = await openSite(site);
    let total = Infinity;
    for (let page = 1; page <= MAX_PAGES && (page - 1) * PAGE_SIZE < total && !(page > 1 && isScrapeDeadlineReached()); page += 1) {
      const result = await searchPage(site, context, page);
      total = result.total;
      if (result.requisitions.length === 0) break;
      for (const requisition of result.requisitions) {
        const job = mapCornerstoneRequisition(site, context.cultureName, requisition);
        if (job) jobs.push(job);
      }
    }
  }
  return jobs;
}

export async function fetchAllCornerstoneJobs(): Promise<ScrapedJob[]> {
  // One board per tenant, so a tenant's career-site host sees one request at a time.
  const byTenant = new Map<string, CornerstoneSite[]>();
  for (const site of getSites()) byTenant.set(site.tenant, [...(byTenant.get(site.tenant) ?? []), site]);
  return scrapeBoards({
    source: 'Cornerstone',
    boards: Array.from(byTenant.values()),
    describeBoard: (sites) => sites[0]?.tenant ?? '',
    concurrency: Number(process.env.CORNERSTONE_CONCURRENCY || DEFAULT_CONCURRENCY),
    fetchBoard: fetchTenant,
  });
}
