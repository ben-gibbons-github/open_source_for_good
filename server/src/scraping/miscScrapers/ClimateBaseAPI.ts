// ClimateBaseAPI.ts
// Handles fetching and normalizing jobs from Climatebase embedded page payload.
import { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { recordScraperUrlTraversal } from '../core/ScrapeDebugTelemetry.js';
import { scraperFetch } from "../core/httpCache/ScraperHttpCache.js";
import { scrapeLog } from '../core/ScrapeLog.js';

const CLIMATEBASE_JOBS_URL = 'https://climatebase.org/jobs';
const FETCH_TIMEOUT = 30000;
const ALGOLIA_BROWSE_ENDPOINT = 'https://8psnffqtxq-dsn.algolia.net/1/indexes/Job_production/browse';
const ALGOLIA_APP_ID = '8PSNFFQTXQ';
const ALGOLIA_API_KEY = process.env.CLIMATEBASE_ALGOLIA_API_KEY ?? '';
const ALGOLIA_BROWSE_HITS_PER_PAGE = 1000;
const MAX_BROWSE_REQUESTS = 500;

const CLIMATEBASE_FACET_FILTERS = [
  'active:true',
  'employer_has_approval:true',
  ['id:-29340874'],
  ['id:-46605467'],
  ['id:-47385433'],
  ['id:-47385435'],
];

const CLIMATEBASE_ATTRIBUTES_TO_RETRIEVE = [
  'id',
  'source',
  'recomm_id',
  'title',
  'name_of_employer',
  'locations',
  'job_types',
  'featured',
  'activation_date',
  'logo',
  'remote_preferences',
  'salary_from',
  'salary_to',
  'salary_period',
  'employer_name',
  'membership_status',
  'employer_membership_status',
  'employer_short_description',
  'sectors',
  'employer_id',
  'featured',
];

interface ClimatebasePayloadJob {
  objectID: string;
  name_of_employer?: string;
  employer_name?: string;
  title: string;
  employer_short_description?: string;
  description?: string;
  locations?: string[];
  remote_preferences?: string[];
  job_types?: string[];
  sectors?: string[];
  salary_from?: number | null;
  salary_to?: number | null;
  salary_period?: string | null;
  salary_currency?: string | null;
  activation_date: string;
}

interface ClimatebaseAlgoliaBrowseResponse {
  hits: ClimatebasePayloadJob[];
  cursor?: string;
}

interface ClimateBaseTraversalSummary {
  plannedUrlCount: number;
  actualUrlCount: number;
  stopReason: string;
}

function decodeHtmlEntities(text: string): string {
  return text
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&#x2F;/g, '/');
}

function extractJSONArrayByKey(html: string, key: string): unknown[] {
  const marker = `"${key}":[`;
  const start = html.indexOf(marker);
  if (start === -1) {
    return [];
  }

  let i = start + marker.length - 1;
  let depth = 0;
  let inString = false;
  let escaped = false;

  while (i < html.length) {
    const ch = html[i];

    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      i++;
      continue;
    }

    if (ch === '"') {
      inString = true;
      i++;
      continue;
    }

    if (ch === '[') {
      depth++;
    } else if (ch === ']') {
      depth--;
      if (depth === 0) {
        const json = html.slice(start + marker.length - 1, i + 1);
        return JSON.parse(json) as unknown[];
      }
    }

    i++;
  }

  return [];
}

function normalizeJob(job: ClimatebasePayloadJob): ScrapedJob {
  const locations = Array.isArray(job.locations) ? job.locations : [];
  const jobTypes = Array.isArray(job.job_types) ? job.job_types : [];
  const sectors = Array.isArray(job.sectors) ? job.sectors : [];
  const remotePrefs = Array.isArray(job.remote_preferences) ? job.remote_preferences : [];
  const employerName = job.employer_name || job.name_of_employer || 'Unknown Company';
  const description = job.description || job.employer_short_description || '';

  const salary = salaryFromRange(job.salary_from, job.salary_to, job.salary_currency || 'USD', salaryPeriodFromLabel(job.salary_period));
  // Determine remote status from remote_preferences
  const remoteStatus = remotePrefs.length > 0 ? remotePrefs.join(', ') : 'On-site';

  return {
    name: job.title,
    company_name: employerName,
    location: locations.length > 0 ? locations[0] : 'Remote',
    remote: remoteStatus,
    location_lat: 0,
    location_lon: 0,
    description: decodeHtmlEntities(description),
    type: jobTypes.length > 0 ? jobTypes[0] : 'Full-time',
    source: 'ClimateBase',
    source_url: `https://climatebase.org/job/${job.objectID}`,
    posted: job.activation_date,
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [...sectors, ...remotePrefs].filter((x) => Boolean(x)),
    ...(salary ? { salary_min: salary.min, salary_max: salary.max, salary_currency: salary.currency, salary_period: salary.period, salary_source: 'posted' as const } : {}),
    meta: [
      ['sector', 'climate'],
      ...metaPairs('category', sectors),
      ...metaPairs('employment_type', jobTypes),
      ...metaPairs('workplace_type', remotePrefs),
    ],
  };
}

async function fetchEmbeddedJobsFromPage(): Promise<ClimatebasePayloadJob[]> {
  const res = await scraperFetch(CLIMATEBASE_JOBS_URL, {
    method: 'GET',
    signal: AbortSignal.timeout(FETCH_TIMEOUT),
  });

  if (!res.ok) {
    throw new Error(`Climatebase jobs page fetch failed: ${res.status} ${res.statusText}`);
  }

  const html = await res.text();
  return extractJSONArrayByKey(html, 'jobs') as ClimatebasePayloadJob[];
}

async function fetchAllClimatebaseJobsRaw(): Promise<{
  jobs: ClimatebasePayloadJob[];
  traversal: ClimateBaseTraversalSummary;
}> {
  if (!ALGOLIA_API_KEY) {
    throw new Error('Missing CLIMATEBASE_ALGOLIA_API_KEY');
  }

  const deduped = new Map<string, ClimatebasePayloadJob>();
  let cursor: string | undefined;
  let requestCount = 0;
  let stopReason = 'completed-no-cursor';

  while (requestCount < MAX_BROWSE_REQUESTS) {
    requestCount += 1;

    const res = await scraperFetch(ALGOLIA_BROWSE_ENDPOINT, {
      method: 'POST',
      signal: AbortSignal.timeout(FETCH_TIMEOUT),
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'x-algolia-application-id': ALGOLIA_APP_ID,
        'x-algolia-api-key': ALGOLIA_API_KEY,
        Referer: 'https://climatebase.org/',
      },
      body: JSON.stringify({
        query: '',
        hitsPerPage: ALGOLIA_BROWSE_HITS_PER_PAGE,
        filters: '',
        facetFilters: CLIMATEBASE_FACET_FILTERS,
        attributesToRetrieve: CLIMATEBASE_ATTRIBUTES_TO_RETRIEVE,
        ...(cursor ? { cursor } : {}),
      }),
    });

    if (!res.ok) {
      throw new Error(`Climatebase Algolia browse failed: ${res.status} ${res.statusText}`);
    }

    const page = (await res.json()) as ClimatebaseAlgoliaBrowseResponse;

    for (const job of page.hits) {
      if (job?.objectID) {
        deduped.set(String(job.objectID), job);
      }
    }

    if (!page.cursor) {
      stopReason = 'completed-no-cursor';
      break;
    }

    cursor = page.cursor;
  }

  if (requestCount >= MAX_BROWSE_REQUESTS) {
    stopReason = 'exceeded-safety-limit';
    throw new Error('Climatebase browse exceeded safety limit before completion.');
  }

  return {
    jobs: Array.from(deduped.values()),
    traversal: {
      plannedUrlCount: MAX_BROWSE_REQUESTS,
      actualUrlCount: requestCount,
      stopReason,
    },
  };
}

export async function fetchAllClimatebaseJobs(): Promise<ScrapedJob[]> {
  let jobs: ClimatebasePayloadJob[] = [];
  let traversal: ClimateBaseTraversalSummary = {
    plannedUrlCount: MAX_BROWSE_REQUESTS,
    actualUrlCount: 0,
    stopReason: 'not-started',
  };

  try {
    const algoliaResult = await fetchAllClimatebaseJobsRaw();
    jobs = algoliaResult.jobs;
    traversal = algoliaResult.traversal;
  } catch (err) {
    scrapeLog.warn(
      `Climatebase Algolia pagination failed, using embedded payload fallback: ${String(err)}`
    );
    const fallbackJobs = await fetchEmbeddedJobsFromPage();
    jobs = fallbackJobs;
    traversal = {
      plannedUrlCount: MAX_BROWSE_REQUESTS + 1,
      actualUrlCount: Math.max(1, traversal.actualUrlCount + 1),
      stopReason: fallbackJobs.length > 0
        ? 'algolia-failed-used-embedded-page'
        : 'algolia-failed-embedded-page-empty',
    };
  } finally {
    recordScraperUrlTraversal({
      sourceName: 'ClimateBase',
      plannedUrlCount: traversal.plannedUrlCount,
      actualUrlCount: traversal.actualUrlCount,
      stopReason: traversal.stopReason,
    });
  }

  if (jobs.length === 0) {
    scrapeLog.warn('Climatebase payload contained no jobs.');
    return [];
  }

  // Keep ingestion non-blocking: do not wait on geocoding during scrape fetch.
  const normalized = jobs.map((job) => {
    const norm = normalizeJob(job);
    norm.location_lat = 0;
    norm.location_lon = 0;
    return norm;
  });
  return normalized;
}
