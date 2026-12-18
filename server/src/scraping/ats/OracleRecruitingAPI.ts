import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { isPartialDescription } from '../db/ScrapedJobsDb.js';
import { employerNameOrUnnamed, UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';
import { decodeEntities } from './EmployerSitesAPI.js';

// Oracle Recruiting Cloud career sites ({host}.fa.{dc}.oraclecloud.com/hcmUI/CandidateExperience/.../sites/{site})
// are used by large employers. Boards are `host|dc|site` lines in data/ats-discovery/oracle.txt, with
// an optional `|name` where the site's title isn't the employer's name ("Dollar General External Career Site").
// A dc of "-" is a tenant without one ({host}.fa.oraclecloud.com: JPMorgan Chase's jpmc).
// The public requisitions API pages 200 jobs at a time with a short description each;
// the careers page's og:site_name gives the employer's name. It returns nothing past the 10,000th
// result, so a bigger site is split by its search facets (posting age, category, location, ...);
// sites list only their top facet values (10 on some), so a query no facet fully splits also
// takes its newest and oldest 10,000 (Dollar General lists ~90k store postings).
const PAGE_SIZE = 200;
const RESULT_WINDOW = 10_000;
const MAX_SPLIT_DEPTH = 4;
const SPLIT_COVERAGE = [0.995, 0.9];
// Response facet -> finder parameter that selects one of its values.
const FACETS: Record<string, string> = {
  postingDatesFacet: 'selectedPostingDatesFacet',
  categoriesFacet: 'selectedCategoriesFacet',
  locationsFacet: 'selectedLocationsFacet',
  titlesFacet: 'selectedTitlesFacet',
  organizationsFacet: 'selectedOrganizationsFacet',
  workLocationsFacet: 'selectedWorkLocationsFacet',
};
const FACETS_LIST = 'POSTING_DATES;CATEGORIES;LOCATIONS;TITLES;ORGANIZATIONS;WORK_LOCATIONS';
const DEFAULT_CONCURRENCY = 4;
const DEFAULT_REQUEST_DELAY_MS = 250;
// Development and test pods copy (or fake) a company's postings and link to sites applicants can't
// use (Kroger's eluq-dev19 mirrors eluq); eubt is a demo tenant of 78k made-up requisitions.
const NON_PRODUCTION_HOST = /-(?:dev|test|tst|stage|uat)\d*(?:-|$)/i;
const DEMO_HOSTS = new Set(['eubt']);

export function isProductionOracleHost(host: string): boolean {
  return !NON_PRODUCTION_HOST.test(host) && !DEMO_HOSTS.has(host.toLowerCase());
}

export interface OracleBoard { host: string; dc: string; site: string; name?: string }

interface OracleRequisition {
  Id?: string;
  Title?: string;
  PostedDate?: string;
  PrimaryLocation?: string;
  PrimaryLocationCountry?: string;
  ShortDescriptionStr?: string;
  WorkplaceTypeCode?: string | null;
  WorkplaceType?: string | null;
  JobSchedule?: string | null;
  JobShift?: string | null;
  JobFamily?: string | null;
  JobFunction?: string | null;
  WorkerType?: string | null;
  ContractType?: string | null;
  ManagerLevel?: string | null;
  StudyLevel?: string | null;
  Department?: string | null;
  Organization?: string | null;
  BusinessUnit?: string | null;
  HotJobFlag?: boolean | null;
  secondaryLocations?: Array<{ Name?: string }>;
}

export function parseBoard(line: string): OracleBoard | null {
  const [host, dc, site, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return host && dc && site ? { host: host.toLowerCase(), dc: dc.toLowerCase(), site, ...(name ? { name } : {}) } : null;
}

export function oracleBaseUrl(board: OracleBoard): string {
  return `https://${board.host}.fa.${board.dc === '-' ? '' : `${board.dc}.`}oraclecloud.com`;
}

async function fetchEmployerName(board: OracleBoard): Promise<string> {
  try {
    const response = await scraperFetch(`${oracleBaseUrl(board)}/hcmUI/CandidateExperience/en/sites/${board.site}`, {
      method: 'GET',
      signal: AbortSignal.timeout(30_000),
      headers: { Accept: 'text/html' },
    });
    const html = response.ok ? await response.text() : '';
    const name = html.match(/og:site_name"\s+content="([^"]{1,120})"/)?.[1]?.trim() || html.match(/<title>([^<]{1,120})<\/title>/)?.[1]?.trim();
    // A site left on Oracle's default title ("Candidate Experience site") names no employer: the list needs a
    // `|name`. The tenant's host ("eexs") is no name either.
    return employerNameOrUnnamed(decodeEntities(name ?? ''));
  } catch {
    return UNNAMED_EMPLOYER;
  }
}

type OracleFacetValue = { Id?: string | number; TotalCount?: number };
type OracleFilters = Record<string, string>;

interface OracleSearchPage {
  jobs: OracleRequisition[];
  total: number;
  facets: Record<string, OracleFacetValue[]>;
}

async function fetchRequisitionPage(
  board: OracleBoard,
  offset: number,
  filters: OracleFilters = {},
  options: { ascending?: boolean; facets?: boolean } = {},
): Promise<OracleSearchPage> {
  const finder = [
    `findReqs;siteNumber=${board.site}`,
    ...(options.facets ? [`facetsList=${FACETS_LIST}`] : []),
    ...Object.entries(filters).map(([param, value]) => `${param}=${value}`),
    `limit=${Math.min(PAGE_SIZE, RESULT_WINDOW - offset)}`,
    `offset=${offset}`,
    `sortBy=${options.ascending ? 'POSTING_DATES_ASC' : 'POSTING_DATES_DESC'}`,
  ].join(',');
  const url = `${oracleBaseUrl(board)}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=${encodeURIComponent(finder)}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new HttpStatusError(response.status, url, response.statusText);
  }
  const payload = await response.json() as { items?: Array<Record<string, unknown> & { TotalJobsCount?: number; requisitionList?: OracleRequisition[] }> };
  const item = payload.items?.[0] ?? {};
  const facets: Record<string, OracleFacetValue[]> = {};
  for (const name of Object.keys(FACETS)) if (Array.isArray(item[name])) facets[name] = item[name] as OracleFacetValue[];
  return { jobs: item.requisitionList ?? [], total: Number(item.TotalJobsCount ?? 0), facets };
}

/**
 * How to split an over-window query: a facet whose values account for (nearly) all its jobs, in the
 * smallest pieces; else the facet covering most (`partial`). Values as big as the query (a parent
 * such as the country) can't split it.
 */
export function chooseOracleSplit(page: OracleSearchPage, filters: OracleFilters): { param: string; values: string[]; partial: boolean } | null {
  const facets = Object.entries(page.facets)
    .filter(([name]) => !(FACETS[name] in filters))
    .map(([name, values]) => {
      const usable = values.filter((value) => value.Id !== undefined && Number(value.TotalCount) > 0 && Number(value.TotalCount) < page.total);
      return {
        param: FACETS[name],
        values: usable.map((value) => String(value.Id)),
        covers: usable.reduce((sum, value) => sum + Number(value.TotalCount), 0),
        largest: Math.max(0, ...usable.map((value) => Number(value.TotalCount))),
      };
    })
    .filter((facet) => facet.values.length > 1);
  for (const coverage of SPLIT_COVERAGE) {
    const [best] = facets.filter((facet) => facet.covers >= page.total * coverage).sort((a, b) => a.largest - b.largest || a.values.length - b.values.length);
    if (best) return { param: best.param, values: best.values, partial: false };
  }
  const [widest] = facets.sort((a, b) => b.covers - a.covers);
  return widest ? { param: widest.param, values: widest.values, partial: true } : null;
}

function mapRequisition(board: OracleBoard, employer: string, job: OracleRequisition): NormalizedPortalJob | null {
  const title = String(job.Title ?? '').trim();
  if (!job.Id || !title) return null;
  const locations = [job.PrimaryLocation, ...(job.secondaryLocations ?? []).map((location) => location.Name)]
    .map((location) => String(location ?? '').trim())
    .filter(Boolean);
  const workplace = `${job.WorkplaceTypeCode ?? ''} ${job.WorkplaceType ?? ''}`;
  return {
    title,
    company: employer,
    location: Array.from(new Set(locations)).join('; ') || String(job.PrimaryLocationCountry ?? '').trim() || 'Unknown',
    remote: /remote/i.test(workplace) ? 'Remote' : /hybrid/i.test(workplace) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(String(job.JobSchedule ?? '')) ? 'Part-time' : 'Full-time',
    sourceUrl: `${oracleBaseUrl(board)}/hcmUI/CandidateExperience/en/sites/${board.site}/job/${job.Id}`,
    posted: job.PostedDate,
    description: sanitizeJobDescription(job.ShortDescriptionStr ?? ''),
    tags: ['OracleRecruiting'],
    meta: [
      ...metaPairs('workplace_type', job.WorkplaceType ?? ''),
      ...metaPairs('employment_type', job.JobSchedule ?? ''),
      ...metaPairs('shift', job.JobShift ?? ''),
      ...metaPairs('category', [job.JobFamily ?? '', job.JobFunction ?? '']),
      ...metaPairs('worker_type', job.WorkerType ?? ''),
      ...metaPairs('contract_type', job.ContractType ?? ''),
      ...metaPairs('management_level', job.ManagerLevel ?? ''),
      ...metaPairs('education', job.StudyLevel ?? ''),
      ...metaPairs('department', [job.Department ?? '', job.Organization ?? '']),
      ...metaPairs('business_unit', job.BusinessUnit ?? ''),
      ...(job.HotJobFlag ? ['hot job'] : []),
    ],
  };
}

// The requisitions list gives each job a short description (ShortDescriptionStr: under 120 characters for 54% of stored
// Oracle jobs, 2026-10-06); the requisition details call gives the whole posting (the owner's "repair missing or truncated
// summaries"). A job whose list description is a stub or teaser gets its details; up to ORACLE_DETAILS_PER_RUN are fetched
// a run, shared by every board, and kept 30 days in the HTTP cache, so each run adds the next ones and replays the rest. A
// job filled this way is marked as the page-filled ones are, so a later run that doesn't reach it keeps its whole text.
const DEFAULT_DETAILS_PER_RUN = 15_000;
let detailsFetchedThisRun = 0;

interface OracleRequisitionDetails {
  ExternalDescriptionStr?: string | null;
  ExternalResponsibilitiesStr?: string | null;
  ExternalQualificationsStr?: string | null;
}

/** The posting's whole text from its details: description, then responsibilities and qualifications when given. */
export function oracleDetailsDescription(details: OracleRequisitionDetails): string {
  return [details.ExternalDescriptionStr, details.ExternalResponsibilitiesStr, details.ExternalQualificationsStr]
    .map((part) => String(part ?? '').trim())
    .filter(Boolean)
    .join('\n');
}

async function addOracleDetails(board: OracleBoard, byUrl: Map<string, NormalizedPortalJob>): Promise<void> {
  const cap = Number(process.env.ORACLE_DETAILS_PER_RUN ?? DEFAULT_DETAILS_PER_RUN);
  for (const [sourceUrl, job] of byUrl) {
    if (!isPartialDescription(job.description)) continue;
    if (isScrapeDeadlineReached() || detailsFetchedThisRun >= cap) return;
    const id = sourceUrl.match(/\/job\/([^/?#]+)$/)?.[1];
    if (!id) continue;
    const finder = `ById;Id="${id}",siteNumber=${board.site}`;
    const url = `${oracleBaseUrl(board)}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=${encodeURIComponent(finder)}`;
    try {
      const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'application/json' } },
        { cacheScope: cacheScopeForDays(30), quiet: true });
      if (!response.fromCache) {
        detailsFetchedThisRun += 1;
        await new Promise((resolve) => setTimeout(resolve, Number(process.env.ORACLE_RECRUITING_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS)));
      }
      if (!response.ok) continue;
      const payload = await response.json() as { items?: OracleRequisitionDetails[] };
      const description = sanitizeJobDescription(oracleDetailsDescription(payload.items?.[0] ?? {}));
      if (!isPartialDescription(description) && description.replace(/<[^>]*>/g, '').length > String(job.description ?? '').replace(/<[^>]*>/g, '').length) {
        byUrl.set(sourceUrl, { ...job, description, descriptionSource: 'job page' });
      }
    } catch {
      // One detail failing leaves that job's short description.
    }
  }
}

type Keep = (jobs: OracleRequisition[]) => void;

/** Pages a query from `from` to the end of its results (or of the 10,000-result window). */
async function pageOracleQuery(board: OracleBoard, filters: OracleFilters, total: number, from: number, ascending: boolean, keep: Keep): Promise<void> {
  for (let offset = from; offset < Math.min(total, RESULT_WINDOW) && !isScrapeDeadlineReached(); offset += PAGE_SIZE) {
    const page = await fetchRequisitionPage(board, offset, filters, { ascending });
    if (page.jobs.length === 0) break;
    keep(page.jobs);
  }
}

/** A query over the result window: its facet slices, plus its newest and oldest 10,000 when no facet covers it. */
async function fetchOracleQuery(board: OracleBoard, filters: OracleFilters, depth: number, keep: Keep): Promise<void> {
  const first = await fetchRequisitionPage(board, 0, filters, { facets: true });
  keep(first.jobs);
  if (first.total <= RESULT_WINDOW) {
    await pageOracleQuery(board, filters, first.total, PAGE_SIZE, false, keep);
    return;
  }
  const split = depth < MAX_SPLIT_DEPTH ? chooseOracleSplit(first, filters) : null;
  for (const value of split?.values ?? []) {
    if (isScrapeDeadlineReached()) return;
    await fetchOracleQuery(board, { ...filters, [split!.param]: value }, depth + 1, keep);
  }
  if (split && !split.partial) return;
  await pageOracleQuery(board, filters, first.total, PAGE_SIZE, false, keep);
  await pageOracleQuery(board, filters, first.total, 0, true, keep);
}

/** A board's first page of jobs and the total it reports, for the board checks (BoardValidation.ts). */
export async function fetchOracleFirstPage(board: OracleBoard): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const first = await fetchRequisitionPage(board, 0);
  if (first.jobs.length === 0) return { jobs: [], total: 0 };
  const employer = board.name ?? await fetchEmployerName(board);
  const jobs = first.jobs.map((job) => mapRequisition(board, employer, job)).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: first.total };
}

async function fetchOracleBoard(board: OracleBoard): Promise<NormalizedPortalJob[]> {
  const first = await fetchRequisitionPage(board, 0);
  if (first.jobs.length === 0) return [];
  const employer = board.name ?? await fetchEmployerName(board);
  const byUrl = new Map<string, NormalizedPortalJob>();
  const keep: Keep = (jobs) => {
    for (const job of jobs) {
      const mapped = mapRequisition(board, employer, job);
      if (mapped) byUrl.set(mapped.sourceUrl, mapped);
    }
  };
  if (first.total > RESULT_WINDOW) {
    await fetchOracleQuery(board, {}, 0, keep);
  } else {
    keep(first.jobs);
    await pageOracleQuery(board, {}, first.total, PAGE_SIZE, false, keep);
  }
  await addOracleDetails(board, byUrl);
  return Array.from(byUrl.values());
}

export async function fetchAllOracleRecruitingJobs(): Promise<ScrapedJob[]> {
  detailsFetchedThisRun = 0;
  const lines = [...parseCsvEnv(process.env.ORACLE_RECRUITING_BOARDS), ...readPlatformDiscoveryLines('oracle')];
  // Every listed site: one tenant's sites can be different brands or units (RPM's Stonhard and Rust-Oleum sites).
  const boards = Array.from(new Map(lines.map(parseBoard)
    .filter((board): board is OracleBoard => board !== null && isProductionOracleHost(board.host))
    .map((board) => [boardKey(board), board])).values());
  // A requisition several of a tenant's sites list is one job, kept under the site the list names (else the first).
  const rank = new Map(boards.map((board, index) => [boardKey(board), (board.name ? 0 : boards.length) + index]));

  const jobs = await scrapeBoards({
    source: 'OracleRecruiting',
    // Every job is needed below: one site's copy of each requisition is kept.
    stream: false,
    boards,
    describeBoard: (board) => `${board.host}.${board.dc}/${board.site}`,
    concurrency: Number(process.env.ORACLE_RECRUITING_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.ORACLE_RECRUITING_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchOracleBoard,
  });
  const byRequisition = new Map<string, { job: ScrapedJob; rank: number }>();
  for (const job of jobs) {
    const url = job.source_url.match(/^https:\/\/([a-z0-9-]+)\.fa\.([a-z0-9]+)\.oraclecloud\.com\/hcmUI\/CandidateExperience\/[a-z-]+\/sites\/([^/]+)\/job\/([^/?#]+)/i);
    const key = url ? `${url[1]}|${url[2]}|${url[4]}` : job.source_url;
    const jobRank = url ? rank.get(`${url[1]}|${url[2]}|${url[3]}`) ?? Number.MAX_SAFE_INTEGER : 0;
    const kept = byRequisition.get(key);
    if (!kept || jobRank < kept.rank) byRequisition.set(key, { job, rank: jobRank });
  }
  return Array.from(byRequisition.values(), (entry) => entry.job);
}

function boardKey(board: OracleBoard): string {
  return `${board.host}|${board.dc}|${board.site}`;
}
