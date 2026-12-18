import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel, type SalaryPeriod } from '../core/SalaryText.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { capKeywords } from '../core/SharedJobTitleKeywords.js';
import { scraperFetch } from "../core/httpCache/ScraperHttpCache.js";
import { scrapeLog } from '../core/ScrapeLog.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';

/** USAJobs rejected the credentials; retrying other keywords can't help. */
class UsaJobsAuthError extends Error {}

const USAJOBS_API_BASE = 'https://data.usajobs.gov/api/search';
const DEFAULT_RESULTS_PER_PAGE = 500;
const DEFAULT_MAX_PAGES = 20;
// Every posting, place by place (2026-10-06): a search without a keyword stops at 10,000 results, and one place stays
// well under it (Texas 1,469, California 1,390, DC 1,276); the 150-keyword sweep had reached 6,432 of them. A posting
// listed in several places comes back once. USAJOBS_KEYWORDS still searches by keyword instead when set.
const USAJOBS_LOCATIONS = [
  'Alabama', 'Alaska', 'Arizona', 'Arkansas', 'California', 'Colorado', 'Connecticut', 'Delaware', 'District of Columbia',
  'Florida', 'Georgia', 'Hawaii', 'Idaho', 'Illinois', 'Indiana', 'Iowa', 'Kansas', 'Kentucky', 'Louisiana', 'Maine',
  'Maryland', 'Massachusetts', 'Michigan', 'Minnesota', 'Mississippi', 'Missouri', 'Montana', 'Nebraska', 'Nevada',
  'New Hampshire', 'New Jersey', 'New Mexico', 'New York', 'North Carolina', 'North Dakota', 'Ohio', 'Oklahoma', 'Oregon',
  'Pennsylvania', 'Rhode Island', 'South Carolina', 'South Dakota', 'Tennessee', 'Texas', 'Utah', 'Vermont', 'Virginia',
  'Washington', 'West Virginia', 'Wisconsin', 'Wyoming', 'Puerto Rico', 'Guam', 'U.S. Virgin Islands', 'American Samoa',
  'Northern Mariana Islands', 'Remote',
  // Overseas posts (mostly defence schools and bases, embassies).
  'Germany', 'Japan', 'South Korea', 'Italy', 'United Kingdom', 'Spain', 'Belgium', 'Bahrain', 'Kuwait', 'Cuba', 'Turkey',
  'Netherlands', 'Portugal', 'Greece', 'Djibouti', 'Qatar', 'Poland',
];
const DEFAULT_USAJOBS_MAX_KEYWORDS = 150;

interface UsaJobsItem {
  MatchedObjectDescriptor?: {
    PositionTitle?: string;
    OrganizationName?: string;
    PositionLocationDisplay?: string;
    PositionURI?: string;
    PublicationStartDate?: string;
    DepartmentName?: string;
    PositionRemuneration?: Array<{ MinimumRange?: string; MaximumRange?: string; RateIntervalCode?: string; Description?: string }>;
    PositionSchedule?: Array<{ Name?: string }>;
    PositionOfferingType?: Array<{ Name?: string }>;
    JobCategory?: Array<{ Name?: string }>;
    JobGrade?: Array<{ Code?: string }>;
    UserArea?: {
      Details?: {
        JobSummary?: string;
        LowGrade?: string;
        HighGrade?: string;
        SecurityClearance?: string;
        TeleworkEligible?: boolean;
        WhoMayApply?: { Name?: string };
      };
    };
  };
}

// USAJobs pay intervals: PA per year, PH per hour, PD per day, PW per week, BW every two weeks, PM per month.
const USAJOBS_PERIODS: Record<string, SalaryPeriod> = { PA: 'year', PH: 'hour', PD: 'day', PW: 'week', PM: 'month' };

function usaJobsMeta(descriptor: NonNullable<UsaJobsItem['MatchedObjectDescriptor']>): JobMetaTag[] {
  const details = descriptor.UserArea?.Details;
  const grade = descriptor.JobGrade?.[0]?.Code;
  const grades = [details?.LowGrade, details?.HighGrade].filter(Boolean).filter((value, index, values) => values.indexOf(value) === index);
  return [
    ['sector', 'government'],
    ...metaPairs('employment_type', (descriptor.PositionSchedule ?? []).map((entry) => entry.Name ?? '')),
    ...metaPairs('contract_type', (descriptor.PositionOfferingType ?? []).map((entry) => entry.Name ?? '')),
    ...metaPairs('category', (descriptor.JobCategory ?? []).map((entry) => entry.Name ?? '')),
    ...metaPairs('department', descriptor.DepartmentName ?? ''),
    ...metaPairs('pay_grade', grade && grades.length > 0 ? `${grade} ${grades.join('-')}` : ''),
    ...metaPairs('clearance', details?.SecurityClearance ?? ''),
    ...metaPairs('who_may_apply', details?.WhoMayApply?.Name ?? ''),
    ...(details?.TeleworkEligible ? ['telework eligible'] : []),
  ];
}

interface UsaJobsResponse {
  SearchResult?: {
    SearchResultItems?: UsaJobsItem[];
  };
}

function getRequiredUsaJobsHeaders(): Record<string, string> | null {
  const apiKey = String(process.env.USAJOBS_API_KEY || '').trim();
  const email = String(process.env.USAJOBS_USER_AGENT_EMAIL || '').trim();
  if (!apiKey || !email) {
    return null;
  }

  return {
    Host: 'data.usajobs.gov',
    'User-Agent': email,
    'Authorization-Key': apiKey,
    Accept: 'application/json',
  };
}

function usaJobsSalary(descriptor: NonNullable<UsaJobsItem['MatchedObjectDescriptor']>) {
  const pay = descriptor.PositionRemuneration?.[0];
  const period = USAJOBS_PERIODS[String(pay?.RateIntervalCode ?? '').toUpperCase()] ?? salaryPeriodFromLabel(pay?.Description);
  return pay && period ? postedSalary(salaryFromRange(pay.MinimumRange, pay.MaximumRange, 'USD', period)) : {};
}

function mapUsaJobsItem(item: UsaJobsItem, keyword: string): NormalizedPortalJob | null {
  const descriptor = item?.MatchedObjectDescriptor;
  if (!descriptor) {
    return null;
  }

  const title = String(descriptor.PositionTitle || '').trim();
  const sourceUrl = String(descriptor.PositionURI || '').trim();

  if (!title || !sourceUrl) {
    return null;
  }

  const location = String(descriptor.PositionLocationDisplay || '').trim() || 'United States';
  const description = String(descriptor.UserArea?.Details?.JobSummary || '').trim();

  return {
    title,
    company: String(descriptor.OrganizationName || 'USAJobs Employer').trim() || 'USAJobs Employer',
    location,
    remote: /remote|telework/i.test(`${title} ${description}`) ? 'Remote' : 'Unknown',
    type: 'Unknown',
    sourceUrl,
    posted: String(descriptor.PublicationStartDate || '').trim() || undefined,
    description,
    ...usaJobsSalary(descriptor),
    tags: ['USAJobs', 'Government', ...(keyword ? [keyword] : [])],
    meta: usaJobsMeta(descriptor),
  };
}

async function fetchUsaJobsKeywordPage(
  search: { keyword: string } | { location: string },
  page: number,
  resultsPerPage: number,
  headers: Record<string, string>,
): Promise<NormalizedPortalJob[]> {
  const url = new URL(USAJOBS_API_BASE);
  const keyword = 'keyword' in search ? search.keyword : '';
  if ('keyword' in search) url.searchParams.set('Keyword', search.keyword);
  else url.searchParams.set('LocationName', search.location);
  url.searchParams.set('ResultsPerPage', String(resultsPerPage));
  url.searchParams.set('Page', String(page));

  try {
    // USAJobs asks for the registered email address as the User-Agent.
    const response = await scraperFetch(url.toString(), {
      method: 'GET',
      signal: AbortSignal.timeout(25_000),
      headers,
    }, { userAgent: headers['User-Agent'] });

    if (response.status === 401 || response.status === 403) {
      throw new UsaJobsAuthError(
        `USAJobs rejected the credentials (${response.status} ${response.statusText}); USAJOBS_API_KEY must be the key issued to USAJOBS_USER_AGENT_EMAIL`,
      );
    }
    if (!response.ok) {
      throw new Error(`Fetch failed: ${response.status} ${response.statusText}`);
    }

    const payload = (await response.json()) as UsaJobsResponse;
    const rows = Array.isArray(payload?.SearchResult?.SearchResultItems)
      ? payload.SearchResult.SearchResultItems
      : [];

    return rows
      .map((row) => mapUsaJobsItem(row, keyword))
      .filter((row): row is NormalizedPortalJob => Boolean(row));
  } catch (error) {
    if (error instanceof UsaJobsAuthError) throw error;
    scrapeLog.warn(`[USAJobsAPI] Failed ${'keyword' in search ? `keyword="${search.keyword}"` : `location="${search.location}"`} page=${page}:`, String(error));
    return [];
  }
}

export async function fetchAllUsaJobs(): Promise<ScrapedJob[]> {
  const headers = getRequiredUsaJobsHeaders();
  if (!headers) {
    scrapeLog.info('[USAJobsAPI] Skipping: set USAJOBS_API_KEY and USAJOBS_USER_AGENT_EMAIL to enable USAJobs ingestion.');
    return [];
  }

  const envKeywords = parseCsvEnv(process.env.USAJOBS_KEYWORDS);
  const maxKeywords = Math.max(1, Number(process.env.USAJOBS_MAX_KEYWORDS || DEFAULT_USAJOBS_MAX_KEYWORDS));
  const searches: Array<{ keyword: string } | { location: string }> = envKeywords.length > 0
    ? capKeywords(envKeywords, maxKeywords).map((keyword) => ({ keyword }))
    : USAJOBS_LOCATIONS.map((location) => ({ location }));
  const maxPages = Math.max(1, Number(process.env.USAJOBS_MAX_PAGES || DEFAULT_MAX_PAGES));
  const resultsPerPage = Math.max(25, Math.min(500, Number(process.env.USAJOBS_RESULTS_PER_PAGE || DEFAULT_RESULTS_PER_PAGE)));

  // Jobs are handed back page by page so a run cut off by its deadline keeps them.
  const byUrl = new Map<string, NormalizedPortalJob>();
  let pagesFetched = 0;
  try {
    scan: for (const search of searches) {
      for (let page = 1; page <= maxPages; page += 1) {
        if (isScrapeDeadlineReached()) {
          reportScrapeIncomplete(`deadline after ${pagesFetched} page(s)`);
          break scan;
        }
        const rows = await fetchUsaJobsKeywordPage(search, page, resultsPerPage, headers);
        pagesFetched += 1;
        if (rows.length === 0) {
          break;
        }
        const newRows = rows.filter((row) => !byUrl.has(row.sourceUrl));
        for (const row of rows) byUrl.set(row.sourceUrl, row);
        await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('USAJobs', newRows));
      }
    }
  } catch (error) {
    if (!(error instanceof UsaJobsAuthError)) throw error;
    scrapeLog.error(`${error.message}; stopping the USAJobs scrape.`);
  }

  return normalizeJobsWithCoordinates('USAJobs', Array.from(byUrl.values()));
}
