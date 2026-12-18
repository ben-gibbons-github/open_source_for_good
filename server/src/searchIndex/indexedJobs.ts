import { getCacheDb } from '../database/connection.js';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import scrapedEmployerCache from '../scraping/core/ScrapedEmployerCache.js';
import { isUnseenStale } from '../scraping/core/JobStaleness.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { getEffectiveJobLocation, parseJobLocations } from '../searching/searchDistance/locationParts.js';
import { isPurelyRemoteJob } from '../searching/searchDistance/remote.js';
import { getCachedLocation, getCacheSize } from '../utils/NameToLonLatCache.js';
import { decodeHaystack } from './haystack.js';
import { buildJobAiPayload } from '../searching/searchMain/metrics.js';
import { getIndexedJobInfo, setIndexedJobInfo, FLAG_CLOSED } from './indexedJobInfo.js';
import { prepareIndexedJob } from './jobDocument.js';
import { applyJobEnrichmentSwitches } from '../scraping/core/JobEnrichment.js';
import { applyDescriptionRules } from '../scraping/core/pageSignals/DescriptionDisplay.js';
import { markMiddlemanEmployers } from '../scraping/core/MiddlemanEmployers.js';
import { dropImplausiblePay } from '../salary/MinimumWage.js';
import { applyIndexedPay, indexedPayOf, type IndexedPay } from '../salary/IndexedPay.js';
import type { IndexedJobRow, SearchIndexStore } from './SearchIndexStore.js';

// Jobs as search sees them with SEARCH_BACKEND=index. Ranking works on light jobs rebuilt from index
// rows (every field it reads, no description); only the jobs a response actually returns are loaded
// in full from the jobs DB (hydrateJobs), with the same preparation a pool load used to apply.

/** Employers resolved once per batch: one company's jobs share one record. */
export type EmployerMemo = Map<string, ScrapedEmployer>;

function bareEmployer(name: string): ScrapedEmployer {
  return {
    name,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_score: 0,
    ai_red_flag_score: 0,
    ai_impact_summary: '',
    ai_impact_score: 0,
    employeeQualityOfLifeScore: 0,
    employeeQualityOfLifeSummary: '',
  };
}

function memoized(companyName: string, memo: EmployerMemo, lookup: (name: string) => ScrapedEmployer | null): ScrapedEmployer {
  const name = companyName.trim() || 'Unknown Employer';
  const key = name.toLowerCase();
  let employer = memo.get(key);
  if (!employer) {
    // Same record a pool load attached: this spelling's, or when it has no AI data another spelling's.
    // Companies without AI data get a bare record without a database read (theirs holds only the name).
    employer = lookup(name) ?? bareEmployer(name);
    memo.set(key, employer);
  }
  return employer;
}

/** The employer's full record (AI summaries included): for postings a response returns, AI calls, stats. */
export function resolveEmployer(companyName: string, memo: EmployerMemo): ScrapedEmployer {
  return memoized(companyName, memo, (name) => scrapedEmployerCache.getEmployerWithAiDataByName(name));
}

/** A score-only record, from memory: all ranking reads (scores, prompt version, location fallback). */
export function resolveRankingEmployer(companyName: string, memo: EmployerMemo): ScrapedEmployer {
  return memoized(companyName, memo, (name) => scrapedEmployerCache.getEmployerScoresByName(name));
}

function hasValidCoordinates(job: ScrapedJob): boolean {
  const { location_lat: lat, location_lon: lon } = job;
  return typeof lat === 'number' && typeof lon === 'number' && Number.isFinite(lat) && Number.isFinite(lon) && !(lat === 0 && lon === 0);
}

interface ResolvedLocations {
  count: number;
  resolved: Array<{ label: string; lat: number; lon: number }>;
}

// Searches resolve the same location strings over and over; the memo is dropped whenever the location
// cache grows (geocoding resolved something new).
const resolvedByLocation = new Map<string, ResolvedLocations>();
let resolvedForCacheSize = -1;
const RESOLVED_MEMO_LIMIT = 300_000;

function cachedLocations(effectiveLocation: string): ResolvedLocations {
  const cacheSize = getCacheSize();
  if (cacheSize !== resolvedForCacheSize) {
    resolvedByLocation.clear();
    resolvedForCacheSize = cacheSize;
  }
  let entry = resolvedByLocation.get(effectiveLocation);
  if (!entry) {
    const locations = parseJobLocations(effectiveLocation);
    entry = {
      count: locations.length,
      resolved: locations.flatMap((location) => {
        const coordinates = getCachedLocation(location);
        return coordinates && Number.isFinite(coordinates.lat) && Number.isFinite(coordinates.lon)
          ? [{ label: location, lat: coordinates.lat, lon: coordinates.lon }]
          : [];
      }),
    };
    if (resolvedByLocation.size >= RESOLVED_MEMO_LIMIT) resolvedByLocation.clear();
    resolvedByLocation.set(effectiveLocation, entry);
  }
  return entry;
}

/**
 * Coordinates from the location cache, as background geocoding used to write them onto pool jobs:
 * a job with several locations gets all of them, the first one as its primary point.
 */
export function applyCachedCoordinates(job: ScrapedJob): void {
  const effectiveLocation = getEffectiveJobLocation(job);
  if (!effectiveLocation || isPurelyRemoteJob(job)) return;
  const { count, resolved } = cachedLocations(effectiveLocation);
  const hasSourceCoordinates = hasValidCoordinates(job);
  if (count === 0 || (hasSourceCoordinates && count <= 1)) return;
  if (resolved.length > 0) {
    job.location_lat = resolved[0].lat;
    job.location_lon = resolved[0].lon;
    job.location_coordinates = count > 1 ? resolved : undefined;
  } else if (!hasSourceCoordinates) {
    job.location_lat = NaN;
    job.location_lon = NaN;
  }
}

/** A light job from an index row. `record` is the decoded haystack when the caller already has it. */
export function lightJobFromRow(store: SearchIndexStore, row: IndexedJobRow, memo: EmployerMemo, record?: Uint32Array): ScrapedJob {
  const componentName = store.componentNameOf(row.component_id) ?? '';
  const job: ScrapedJob = {
    name: row.title,
    company_name: row.company,
    location: row.location,
    remote: row.remote,
    type: row.type,
    source: row.source ?? componentName,
    source_url: row.url ?? (row.job_key.startsWith('url:') ? row.job_key.slice(4) : ''),
    posted: row.posted ?? (row.posted_ms !== null ? new Date(row.posted_ms).toISOString() : ''),
    description: '',
    // Scrapers store 0/0 for "no coordinates"; applyCachedCoordinates fills them in as geocoding did.
    location_lat: row.lat ?? 0,
    location_lon: row.lon ?? 0,
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
    last_seen_at: new Date(row.seen_ms).toISOString(),
    is_stale: isUnseenStale(row.seen_ms),
    ...((row.flags & FLAG_CLOSED) !== 0 ? { is_closed: true } : {}),
  };
  job.scrapedEmployer = resolveRankingEmployer(row.company, memo);
  setIndexedJobInfo(job, {
    componentName,
    jobKey: row.job_key,
    rid: row.rid,
    flags: row.flags,
    record: record ?? decodeHaystack(row.haystack),
    descriptionCountry: row.description_country,
  });
  applyCachedCoordinates(job);
  // Its pay, so the ranking scores the pay the tile shows (2026-10-17; salary/IndexedPay.ts).
  applyIndexedPay(job, row);
  return job;
}

/**
 * The stored postings' pay fields only (no description parsed), for the index's pay backfill: json_extract in SQLite,
 * about 5,000 rows a batch. Keyed by component and job key, as loadFullJobs.
 */
export function loadStoredPay(refs: ReadonlyArray<{ componentName: string; jobKey: string }>): Map<string, IndexedPay> {
  const found = new Map<string, IndexedPay>();
  if (refs.length === 0) return found;
  const rows = getCacheDb().prepare(`SELECT component_name, job_key,
      json_extract(payload_json, '$.salary_min') AS salary_min, json_extract(payload_json, '$.salary_max') AS salary_max,
      json_extract(payload_json, '$.salary_currency') AS salary_currency, json_extract(payload_json, '$.salary_period') AS salary_period,
      json_extract(payload_json, '$.salary_source') AS salary_source, json_extract(payload_json, '$.location') AS location
    FROM scraped_jobs
    WHERE (component_name, job_key) IN (SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?))`)
    .all(JSON.stringify(refs.map((ref) => [ref.componentName, ref.jobKey]))) as Array<Record<string, unknown>>;
  for (const row of rows) {
    found.set(`${row.component_name}\u0000${row.job_key}`, indexedPayOf(row as Parameters<typeof indexedPayOf>[0]));
  }
  return found;
}

interface PayloadRow {
  component_name: string;
  job_key: string;
  payload_json: string;
}

/** Full postings for (component, job key) pairs, prepared like a pool load; missing rows are skipped. */
export function loadFullJobs(refs: ReadonlyArray<{ componentName: string; jobKey: string }>, memo: EmployerMemo = new Map()): Map<string, ScrapedJob> {
  const found = new Map<string, ScrapedJob>();
  if (refs.length === 0) return found;
  const db = getCacheDb();
  const statement = db.prepare(`SELECT component_name, job_key, payload_json FROM scraped_jobs
    WHERE (component_name, job_key) IN (SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?))`);
  const rows = statement.all(JSON.stringify(refs.map((ref) => [ref.componentName, ref.jobKey]))) as unknown as PayloadRow[];
  for (const row of rows) {
    try {
      const job = applyJobEnrichmentSwitches(prepareIndexedJob(row.component_name, JSON.parse(row.payload_json) as ScrapedJob));
      job.scrapedEmployer = resolveEmployer(String(job.company_name ?? ''), memo);
      applyCachedCoordinates(job);
      found.set(`${row.component_name}\u0000${row.job_key}`, job);
    } catch {
      // A malformed payload leaves the light job in place.
    }
  }
  return found;
}

/** Full postings in place of light jobs (other jobs, e.g. ones a user added, pass through). */
export function hydrateJobs(jobs: readonly ScrapedJob[]): ScrapedJob[] {
  const refs = jobs.flatMap((job) => {
    const info = getIndexedJobInfo(job);
    return info ? [{ componentName: info.componentName, jobKey: info.jobKey }] : [];
  });
  if (refs.length === 0) return [...jobs];
  const full = loadFullJobs(refs);
  return jobs.map((job) => {
    const info = getIndexedJobInfo(job);
    const posting = info && full.get(`${info.componentName}\u0000${info.jobKey}`);
    if (!posting) return job;
    // What the index knows about the job's scrapes (the stored posting doesn't carry it).
    posting.last_seen_at = job.last_seen_at;
    posting.is_stale = job.is_stale;
    if (job.is_closed) posting.is_closed = true;
    return posting;
  });
}

/**
 * Wrappers (search results) with full postings and full employer records: returns new wrapper objects
 * (the input stays light), their AI payload rebuilt with the summaries ranking went without. Only for
 * results going to the browser: descriptions are cut to what each job page offers (DescriptionDisplay.ts).
 */
export function hydrateWrappers<T extends { job: ScrapedJob; aiPayload?: unknown }>(wrappers: readonly T[]): T[] {
  const jobs = hydrateJobs(wrappers.map((wrapper) => wrapper.job));
  // These go to the browser: no pay figure far below the country's minimum wage (MinimumWage.ts: a misread figure, the
  // estimate stands in), descriptions only as far as each job page offers them, and a staffing agency or job board shown
  // as the employer marked as one.
  const postings = wrappers.flatMap((wrapper, index) => (jobs[index] === wrapper.job ? [] : [{
    job: jobs[index],
    componentName: getIndexedJobInfo(wrapper.job)?.componentName,
  }]));
  dropImplausiblePay(postings.map((posting) => posting.job));
  applyDescriptionRules(postings);
  markMiddlemanEmployers(postings);
  return wrappers.map((wrapper, index) => {
    if (jobs[index] === wrapper.job) return wrapper;
    return 'aiPayload' in wrapper ? { ...wrapper, job: jobs[index], aiPayload: buildJobAiPayload(jobs[index]) } : { ...wrapper, job: jobs[index] };
  });
}
