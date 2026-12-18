import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { fetchJson, parseCsvEnv, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isStreamedJobs } from '../core/ScrapeRunContext.js';

const DEFAULT_RECRUITEE_BOARDS = ['bunq'];
const DEFAULT_RECRUITEE_CONCURRENCY = 3;
const DEFAULT_RECRUITEE_REQUEST_DELAY_MS = 250;

interface RecruiteeLocation {
  name?: string;
  city?: string;
  state?: string;
  country?: string;
}

interface RecruiteeOffer {
  title?: string;
  company_name?: string;
  careers_url?: string;
  published_at?: string;
  description?: string;
  requirements?: string;
  employment_type_code?: string;
  department?: string;
  category_code?: string;
  location?: string;
  locations?: RecruiteeLocation[];
  remote?: boolean;
  tags?: string[];
  status?: string;
  salary?: { min?: string | number | null; max?: string | number | null; currency?: string | null; period?: string | null } | null;
  experience_code?: string | null;
  education_code?: string | null;
  min_hours?: number | null;
  max_hours?: number | null;
  hybrid?: boolean;
  on_site?: boolean;
}

interface RecruiteeResponse {
  offers?: RecruiteeOffer[];
}

function stripHtml(value: string): string {
  return value.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

function formatEmploymentType(value: string | undefined): string {
  const normalized = String(value ?? '').trim();
  if (!normalized) {
    return 'Unknown';
  }
  return normalized
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function getLocation(offer: RecruiteeOffer): string {
  const directLocation = String(offer.location ?? '').trim();
  if (directLocation) {
    return directLocation;
  }

  const locations = Array.isArray(offer.locations) ? offer.locations : [];
  return locations
    .map((location) =>
      [location.name || location.city, location.state, location.country]
        .map((value) => String(value ?? '').trim())
        .filter(Boolean)
        .filter((value, index, values) => values.indexOf(value) === index)
        .join(', '),
    )
    .filter(Boolean)
    .join(' / ') || 'Unknown';
}

function mapRecruiteeOffer(offer: RecruiteeOffer, board: string, boardName?: string): NormalizedPortalJob | null {
  const title = String(offer.title ?? '').trim();
  const sourceUrl = String(offer.careers_url ?? '').trim();
  if (!title || !sourceUrl || (offer.status && offer.status !== 'published')) {
    return null;
  }

  const location = getLocation(offer);
  const tags = [
    offer.department,
    offer.category_code,
    ...(Array.isArray(offer.tags) ? offer.tags : []),
    'Recruitee',
  ]
    .map((tag) => String(tag ?? '').trim())
    .filter(Boolean);

  return {
    title,
    company: boardName || String(offer.company_name ?? '').trim() || prettifyCompanySlug(board),
    location,
    remote: offer.remote || /remote/i.test(location) ? 'Remote' : 'On-site',
    type: formatEmploymentType(offer.employment_type_code),
    sourceUrl,
    posted: String(offer.published_at ?? '').trim() || undefined,
    description: stripHtml(`${offer.description ?? ''} ${offer.requirements ?? ''}`),
    tags,
    ...postedSalary(salaryFromRange(offer.salary?.min, offer.salary?.max, offer.salary?.currency, salaryPeriodFromLabel(offer.salary?.period))),
    meta: [
      ...seniorityPairs(offer.experience_code ?? ''),
      ...metaPairs('education', String(offer.education_code ?? '').replace(/_/g, ' ')),
      ...metaPairs('employment_type', String(offer.employment_type_code ?? '').replace(/_/g, ' ')),
      ...metaPairs('category', String(offer.category_code ?? '').replace(/_/g, ' ')),
      ...metaPairs('department', offer.department ?? ''),
      ...metaPairs('hours_per_week', offer.min_hours || offer.max_hours ? [offer.min_hours, offer.max_hours].filter(Boolean).filter((value, index, values) => values.indexOf(value) === index).join('-') : ''),
      ...metaPairs('workplace_type', offer.remote ? 'remote' : offer.hybrid ? 'hybrid' : offer.on_site ? 'on-site' : ''),
      ...(offer.tags ?? []).map((tag) => String(tag)),
    ],
  };
}

/** One board's open jobs. */
export async function fetchRecruiteeBoard(board: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const payload = (await fetchJson(
    `https://${encodeURIComponent(board)}.recruitee.com/api/offers/`,
  )) as RecruiteeResponse;
  return (Array.isArray(payload.offers) ? payload.offers : [])
    .map((offer) => mapRecruiteeOffer(offer, board, boardName))
    .filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllRecruiteeJobs(): Promise<ScrapedJob[]> {
  const boards = parseCsvEnv(process.env.RECRUITEE_BOARDS);
  const configuredBoards = Array.from(new Set([
    ...(boards.length > 0 ? boards : DEFAULT_RECRUITEE_BOARDS),
    ...getDiscoveredCompanySlugs('recruitee'),
  ]));

  // A name given in the board file wins: it tells apart employers whose own names are shared with another company.
  const names = getDiscoveredBoardNames('recruitee');
  const jobs = await scrapeBoards({
    source: 'Recruitee',
    boards: configuredBoards,
    // Recruitee answers 429 quickly under parallel load.
    concurrency: Number(process.env.RECRUITEE_CONCURRENCY || DEFAULT_RECRUITEE_CONCURRENCY),
    requestDelayMs: Number(process.env.RECRUITEE_REQUEST_DELAY_MS || DEFAULT_RECRUITEE_REQUEST_DELAY_MS),
    fetchBoard: (board) => fetchRecruiteeBoard(board, names.get(board)),
  });

  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) {
    dedup.set(job.source_url, job);
  }
  return Array.from(dedup.values());
}
