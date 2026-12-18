import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { HttpStatusError, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';
import { prettifyCompanyName } from '../aggregators/MyCareersFutureAPI.js';

// ADP Workforce Now career centers (workforcenow.adp.com/mascsr/default/mdf/recruitment/
// recruitment.html?cid=...), used by thousands of small and mid-size US employers. The public
// career-center API lists 20 requisitions per page with title, place, schedule and often a pay range;
// the employer's name comes from its client settings ("client-features": ClientName). Career-center
// ids are lines in data/ats-discovery/adp-workforcenow.txt (`cid` or `cid|name`), or
// ADP_WORKFORCENOW_CIDS (which then replaces the list).
const API_BASE = 'https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing';
const PAGE_SIZE = 20;
const MAX_PAGES = 100;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 250;

export interface AdpCareerCenter {
  cid: string;
  name?: string;
}

interface AdpField { nameCode?: { codeValue?: string }; categoryCode?: { codeValue?: string }; stringValue?: string; codeValue?: string; shortName?: string }

interface AdpRequisition {
  itemID?: string;
  requisitionTitle?: string;
  postDate?: string;
  payGradeRange?: { minimumRate?: { amountValue?: number; currencyCode?: string }; maximumRate?: { amountValue?: number; currencyCode?: string } };
  workLevelCode?: { shortName?: string };
  customFieldGroup?: { codeFields?: AdpField[]; stringFields?: AdpField[] };
  requisitionLocations?: Array<{ nameCode?: { shortName?: string }; address?: { cityName?: string; countrySubdivisionLevel1?: { codeValue?: string }; countryCode?: string } }>;
  organizationalUnits?: Array<{ nameCode?: { shortName?: string }; typeCode?: { shortName?: string } }>;
}

export function parseAdpCareerCenterLine(line: string): AdpCareerCenter | null {
  const [cid, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[0-9a-f-]{36}$/i.test(cid ?? '') ? { cid: cid.toLowerCase(), ...(name ? { name } : {}) } : null;
}

function getCareerCenters(): AdpCareerCenter[] {
  const parse = (lines: string[]) => lines.map(parseAdpCareerCenterLine).filter((center): center is AdpCareerCenter => center !== null);
  const only = parse(parseCsvEnv(process.env.ADP_WORKFORCENOW_CIDS));
  const centers = only.length > 0 ? only : parse(readPlatformDiscoveryLines('adp-workforcenow'));
  return Array.from(new Map(centers.map((center) => [center.cid, center])).values());
}

function field(fields: AdpField[] | undefined, code: string): AdpField | undefined {
  return fields?.find((entry) => entry.nameCode?.codeValue === code || entry.categoryCode?.codeValue === code);
}

/** "Postle Operating LLC" from a career center's client settings. */
export function adpClientName(features: { meta?: { customFieldGroup?: { stringFields?: AdpField[] } } }): string {
  // Legal names, often in capitals: "LADD MEMORIAL HOSPITAL" -> "Ladd Memorial Hospital".
  return prettifyCompanyName(String(field(features.meta?.customFieldGroup?.stringFields, 'ClientName')?.stringValue ?? '').replace(/\s+/g, ' ').trim())
    .replace(/\b(Llc|Llp|Pllc|Lp)\b/g, (suffix) => suffix.toUpperCase());
}

function location(requisition: AdpRequisition): string {
  const places = (requisition.requisitionLocations ?? []).map((place) => {
    const label = String(place.nameCode?.shortName ?? '').replace(/\s+/g, ' ').trim();
    if (label) return label;
    const address = place.address;
    return [address?.cityName, address?.countrySubdivisionLevel1?.codeValue, address?.countryCode].filter(Boolean).join(', ');
  }).filter(Boolean);
  return Array.from(new Set(places)).slice(0, 3).join('; ');
}

export function mapAdpRequisition(center: AdpCareerCenter, employer: string, requisition: AdpRequisition): NormalizedPortalJob | null {
  const title = String(requisition.requisitionTitle ?? '').trim();
  if (!requisition.itemID || !title) return null;
  const place = location(requisition);
  const schedule = String(requisition.workLevelCode?.shortName ?? '').trim();
  const payType = field(requisition.customFieldGroup?.codeFields, 'SalaryType')?.shortName;
  const pay = requisition.payGradeRange;
  const salary = pay ? salaryFromRange(pay.minimumRate?.amountValue, pay.maximumRate?.amountValue, pay.minimumRate?.currencyCode ?? pay.maximumRate?.currencyCode, salaryPeriodFromLabel(payType)) : null;
  const externalId = field(requisition.customFieldGroup?.stringFields, 'ExternalJobID')?.stringValue;
  const postedMs = Date.parse(String(requisition.postDate ?? ''));
  return {
    title,
    company: employer || center.name || UNNAMED_EMPLOYER,
    location: place || 'United States',
    remote: /remote/i.test(`${title} ${place}`) ? 'Remote' : 'Unknown',
    type: /part/i.test(schedule) ? 'Part-time' : /temp|seasonal/i.test(schedule) ? 'Temporary' : 'Full-time',
    sourceUrl: `https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=${center.cid}&ccId=19000101_000001&jobId=${encodeURIComponent(externalId || requisition.itemID)}&lang=en_US`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: '',
    ...postedSalary(salary),
    tags: ['ADP'],
    meta: [
      ...metaPairs('employment_type', schedule),
      ...metaPairs('department', (requisition.organizationalUnits ?? []).map((unit) => unit.nameCode?.shortName ?? '')),
    ],
  };
}

async function fetchJson<T>(url: string, days: number): Promise<T | null> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(45_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(days) });
  if (response.status === 404) throw new HttpStatusError(404, url, response.statusText);
  // ADP answers an unknown or closed career center with a 500.
  if (!response.ok) return null;
  return await response.json() as T;
}

async function fetchCareerCenter(center: AdpCareerCenter): Promise<NormalizedPortalJob[]> {
  const query = `cid=${center.cid}&lang=en_US&locale=en_US`;
  const requisitions = new Map<string, AdpRequisition>();
  let total = Infinity;
  for (let page = 0; page < MAX_PAGES && requisitions.size < total && !isScrapeDeadlineReached(); page += 1) {
    const data = await fetchJson<{ jobRequisitions?: AdpRequisition[]; meta?: { totalNumber?: number } }>(
      `${API_BASE}/v1/job-requisitions?${query}&$top=${PAGE_SIZE}${page > 0 ? `&$skip=${page * PAGE_SIZE}` : ''}`, 1);
    const rows = data?.jobRequisitions ?? [];
    total = Number(data?.meta?.totalNumber ?? rows.length);
    const before = requisitions.size;
    for (const row of rows) if (row.itemID) requisitions.set(row.itemID, row);
    if (rows.length === 0 || requisitions.size === before) break;
  }
  if (requisitions.size === 0) return [];
  // An employer's name rarely changes: its settings are kept for a month.
  const features = center.name ? null : await fetchJson<{ meta?: { customFieldGroup?: { stringFields?: AdpField[] } } }>(
    `${API_BASE}/client-features?${query}&ccId=19000101_000001`, 30);
  const employer = center.name ?? (features ? adpClientName(features) : '');
  return Array.from(requisitions.values()).map((row) => mapAdpRequisition(center, employer, row)).filter((job): job is NormalizedPortalJob => job !== null);
}

/** A career center's first page and the total it reports, for `boards -- check adp-workforcenow`. */
export async function fetchAdpWorkforceNowFirstPage(cid: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const center: AdpCareerCenter = { cid, ...(name ? { name } : {}) };
  const query = `cid=${cid}&lang=en_US&locale=en_US`;
  const data = await fetchJson<{ jobRequisitions?: AdpRequisition[]; meta?: { totalNumber?: number } }>(
    `${API_BASE}/v1/job-requisitions?${query}&$top=${PAGE_SIZE}`, 1);
  const rows = data?.jobRequisitions ?? [];
  if (rows.length === 0) return { jobs: [], total: 0 };
  const features = name ? null : await fetchJson<{ meta?: { customFieldGroup?: { stringFields?: AdpField[] } } }>(
    `${API_BASE}/client-features?${query}&ccId=19000101_000001`, 30);
  const employer = name ?? (features ? adpClientName(features) : '');
  const jobs = rows.map((row) => mapAdpRequisition(center, employer, row)).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: Number(data?.meta?.totalNumber ?? rows.length) };
}

/**
 * One ADP client can have several career centers listing the same requisitions (Plum Market's two cids): the employer
 * and the job id (ADP's job ids are only unique within a client) identify a posting. null for a URL without them.
 */
export function adpPostingKey(companyName: unknown, sourceUrl: unknown): string | null {
  const jobId = /[?&]jobId=([^&#]+)/.exec(String(sourceUrl ?? ''))?.[1];
  const company = String(companyName ?? '').trim().toLowerCase();
  return jobId && company ? `${company}|${decodeURIComponent(jobId)}` : null;
}

export async function fetchAllAdpWorkforceNowJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'AdpWorkforceNow',
    boards: getCareerCenters(),
    describeBoard: (center) => center.cid,
    concurrency: Number(process.env.ADP_WORKFORCENOW_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.ADP_WORKFORCENOW_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchCareerCenter,
    duplicateKey: (job) => adpPostingKey(job.company, job.sourceUrl),
  });
}
