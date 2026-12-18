import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// GreetingHR career sites ({sub}.career.greetinghr.com, or the employer's own domain they redirect to): the ATS many Korean
// firms hire through (Musinsa, Kurly, Zigbang...). A site's home page carries every open posting in its page data (Next.js
// __NEXT_DATA__, the dehydrated query ['openings']): title, office, employment type, open and due dates. A posting's own
// page adds its description. robots.txt allows the career pages (apply pages excepted); some sites disallow everything,
// and the robots check leaves those out. GreetingHR's terms are its contract with the firms that use it ("members");
// the career pages link none of them (terms/SourceTerms.ts). Sites: `host|Name` lines in
// data/ats-discovery/greetinghr.txt, or GREETINGHR_SITES (which then replaces the list).

const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 500;
const MAX_REDIRECTS = 5;
// A posting's own page gives its description. Pages are kept 30 days in the HTTP cache, and at most
// GREETINGHR_DETAILS_PER_RUN are read from the site a run; a job filled this way keeps its text when a later run doesn't
// reach its page (descriptionSource 'job page', ScrapedJobsDb.withPageDescription).
const DETAIL_CACHE_DAYS = 30;
const DEFAULT_DETAILS_PER_RUN = 5_000;
let detailsFetchedThisRun = 0;

export interface GreetingHrSite {
  host: string;
  name: string;
}

interface Place { location?: string | null; place?: string | null; detailPlace?: string | null; workFromHome?: boolean | null }
interface JobPosition {
  workspacePlace?: Place | null;
  workspaceOccupation?: { occupation?: string | null } | null;
  workspaceJob?: { job?: string | null } | null;
  jobPositionCareer?: { careerType?: string | null; careerFrom?: number | null; careerTo?: number | null } | null;
  jobPositionEmployment?: { employmentType?: string | null } | null;
}
export interface GreetingHrOpening {
  openingId?: number;
  title?: string;
  deploy?: boolean;
  openDate?: string | null;
  dueDate?: string | null;
  workspaceDivision?: { division?: string | null } | null;
  group?: { name?: string | null } | null;
  openingJobPosition?: { openingJobPositions?: JobPosition[] | null } | null;
}
interface DehydratedQuery { queryKey?: unknown[]; state?: { data?: unknown } }
interface NextData {
  props?: { pageProps?: {
    careerBaseInfo?: { workspace?: { name?: string | null } | null } | null;
    dehydratedState?: { queries?: DehydratedQuery[] } | null;
    openingsInfo?: { openingId?: number; status?: string | null; detail?: string | null } | null;
  } };
}

export function parseGreetingHrSiteLine(line: string): GreetingHrSite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(host ?? '') ? { host: host.toLowerCase(), name } : null;
}

function getSites(): GreetingHrSite[] {
  const parse = (lines: string[]) => lines.map(parseGreetingHrSiteLine).filter((site): site is GreetingHrSite => site !== null);
  const only = parse(parseCsvEnv(process.env.GREETINGHR_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('greetinghr'));
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

/** The page data of a Next.js page, or null. */
export function readNextData(html: string): NextData | null {
  const match = html.match(/<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/);
  if (!match) return null;
  try {
    return JSON.parse(match[1]) as NextData;
  } catch {
    return null;
  }
}

export function openingsIn(data: NextData | null): GreetingHrOpening[] | null {
  const query = data?.props?.pageProps?.dehydratedState?.queries?.find((entry) => Array.isArray(entry.queryKey) && entry.queryKey[0] === 'openings');
  return Array.isArray(query?.state?.data) ? query.state.data as GreetingHrOpening[] : null;
}

function clean(value: string | null | undefined): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim();
}

const HANGUL = /[가-힣]/;
// A standing pool for future openings, not an opening ("인재풀", "Talent Pool").
const TALENT_POOL = /인재\s*풀|인재\s*DB|talent\s*pool|talent\s*community/i;

function employmentType(code: string): string {
  if (/PART_TIME/i.test(code)) return 'Part-time';
  if (/INTERN/i.test(code)) return 'Internship';
  if (/CONTRACT|FREELANC|DISPATCH|TEMP/i.test(code)) return 'Contract';
  return 'Full-time';
}

/** A place as written, with the country added when the place is written in Korean (most sites name an office, not a city). */
function formatPlace(place: Place | null | undefined): string {
  const text = clean(place?.place) || clean(place?.location);
  if (!text) return '';
  return HANGUL.test(text) ? `${text}, South Korea` : text;
}

function careerLabel(career: JobPosition['jobPositionCareer']): string {
  const type = clean(career?.careerType);
  if (/NEWCOMER|ENTRY/i.test(type)) return 'Entry level';
  if (/EXPERIENCED/i.test(type)) {
    const from = Number(career?.careerFrom);
    return Number.isFinite(from) && from > 0 ? `${from}+ years' experience` : 'Experienced';
  }
  return '';
}

export function mapGreetingHrOpening(site: GreetingHrSite, base: string, workspaceName: string, opening: GreetingHrOpening, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = clean(opening.title);
  if (!title || !Number.isFinite(Number(opening.openingId)) || opening.deploy === false || TALENT_POOL.test(title)) return null;
  const dueMs = Date.parse(String(opening.dueDate ?? ''));
  if (Number.isFinite(dueMs) && dueMs < nowMs) return null;
  const positions = opening.openingJobPosition?.openingJobPositions ?? [];
  const places = [...new Set(positions.map((position) => formatPlace(position.workspacePlace)).filter(Boolean))];
  const remote = positions.length > 0 && positions.every((position) => position.workspacePlace?.workFromHome) ? 'Remote' : 'Unknown';
  const first = positions[0];
  const division = clean(opening.workspaceDivision?.division);
  const occupation = clean(first?.workspaceOccupation?.occupation);
  const job = clean(first?.workspaceJob?.job);
  const career = careerLabel(first?.jobPositionCareer);
  const type = employmentType(clean(first?.jobPositionEmployment?.employmentType));
  const company = site.name || clean(opening.group?.name) || workspaceName;
  return {
    title,
    company,
    location: places.join('; ') || (remote === 'Remote' ? 'Remote' : 'South Korea'),
    remote,
    type,
    sourceUrl: `${base}/o/${Number(opening.openingId)}`,
    posted: opening.openDate ? new Date(opening.openDate).toISOString() : undefined,
    // Filled from the posting's own page when it's read (fetchDetails); until then, what the list says about it.
    description: [occupation, job, division, career, type].filter(Boolean).join(' · '),
    tags: ['GreetingHR', 'KR', occupation, job].filter(Boolean),
    meta: [
      ...metaPairs('division', division),
      ...metaPairs('closes', Number.isFinite(dueMs) ? new Date(dueMs).toISOString().slice(0, 10) : ''),
    ],
  };
}

/** Follows redirects one hop at a time (each host's robots.txt is checked); returns the final URL and page. */
async function fetchFollowing(url: string, cacheDays: number): Promise<{ url: string; html: string; fromCache: boolean }> {
  let current = url;
  let fromCache = true;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
    const response = await scraperFetch(current, {
      method: 'GET',
      redirect: 'manual',
      signal: AbortSignal.timeout(60_000),
      headers: { Accept: 'text/html' },
    }, { cacheScope: cacheScopeForDays(cacheDays) });
    fromCache &&= response.fromCache;
    if (response.status >= 300 && response.status < 400) {
      const location = response.headers.get('location');
      if (!location) throw new HttpStatusError(response.status, current, 'redirect without a location');
      current = new URL(location, current).toString();
      continue;
    }
    if (!response.ok) throw new HttpStatusError(response.status, current, response.statusText);
    return { url: current, html: await response.text(), fromCache };
  }
  throw new HttpStatusError(508, url, 'too many redirects');
}

/** Each posting's description, from its own page (openingsInfo.detail), while this run's allowance lasts. */
async function fetchDetails(jobs: NormalizedPortalJob[]): Promise<void> {
  const cap = Number(process.env.GREETINGHR_DETAILS_PER_RUN ?? DEFAULT_DETAILS_PER_RUN);
  for (const job of jobs) {
    if (isScrapeDeadlineReached() || detailsFetchedThisRun >= cap) return;
    try {
      const { html, fromCache } = await fetchFollowing(job.sourceUrl, DETAIL_CACHE_DAYS);
      if (!fromCache) detailsFetchedThisRun += 1;
      const info = readNextData(html)?.props?.pageProps?.openingsInfo;
      const detail = sanitizeJobDescription(String(info?.detail ?? ''));
      if (detail) {
        job.description = detail;
        job.descriptionSource = 'job page';
      }
    } catch {
      // The list's summary stays this run.
    }
  }
}

export async function fetchGreetingHrSite(site: GreetingHrSite): Promise<NormalizedPortalJob[]> {
  const { url, html } = await fetchFollowing(`https://${site.host}/`, 1);
  const data = readNextData(html);
  const openings = openingsIn(data);
  if (!openings) throw new HttpStatusError(404, url, 'no openings list on the page');
  // Postings live under the page's locale ("https://www.musinsacareers.com/ko/home" -> ".../ko/o/{id}").
  const final = new URL(url);
  const locale = final.pathname.split('/').filter(Boolean)[0] ?? '';
  const base = `${final.origin}${/^[a-z]{2}$/.test(locale) ? `/${locale}` : ''}`;
  const workspaceName = clean(data?.props?.pageProps?.careerBaseInfo?.workspace?.name);
  const jobs = openings.map((opening) => mapGreetingHrOpening(site, base, workspaceName, opening)).filter((job): job is NormalizedPortalJob => job !== null);
  await fetchDetails(jobs);
  return jobs;
}

export async function fetchAllGreetingHrJobs(): Promise<ScrapedJob[]> {
  detailsFetchedThisRun = 0;
  return scrapeBoards({
    source: 'GreetingHR',
    boards: getSites(),
    describeBoard: (site) => site.host,
    concurrency: Number(process.env.GREETINGHR_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.GREETINGHR_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchGreetingHrSite,
  });
}
