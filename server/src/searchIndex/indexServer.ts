import { warmSalaryEstimates } from '../salary/SalaryEstimates.js';
import { buildScrapeLoadDebugStats, type ScrapeLoadDebugStats } from '../scraping/core/ScrapeDebugTelemetry.js';
import { onEmployerSaved } from '../scraping/core/ScrapedEmployerCache.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { shouldRunBackgroundAiInCurrentEnvironment, shouldRunBackgroundGeocodeInCurrentEnv } from '../scraping/core/main/scrapeRuntime.js';
import { loadSearchSuggestions } from '../searching/searchSuggestions/SearchSuggestion.js';
import type { EmployerRecord, EmployerSearchPayload, EmployerSearchResult } from '../searching/searchEmployers/EmployerSearchInterfaces.js';
import type { ServerJobCorpusSummary } from '../server/DebugStats.js';
import { topTagCloudEntries, type TagCloudEntry } from '../server/TagCloud.js';
import { startBackgroundAiEnrichmentForEmployers } from '../utils/BackgroundAiEnrichment.js';
import { onBackgroundGeocodeComplete, startBackgroundGeocodeJobs } from '../utils/BackgroundGeocode.js';
import { computeWeightedServerDebugCoverageStats } from '../utils/debugStats/coverage.js';
import type { ServerDebugCoverageStats } from '../utils/debugStats/types.js';
import { readStoredSuggestions } from './derivedData.js';
import { CorpusCollector, CoverageCollector, DerivedDataCollector, EmployerQueueCollector, GeocodeCollector, type IndexCorpusSummary } from './indexCollectors.js';
import { EmployerDirectory } from './indexedEmployers.js';
import { lightJobFromRow, loadFullJobs, loadStoredPay, resolveEmployer, resolveRankingEmployer, type EmployerMemo } from './indexedJobs.js';
import { isEmployerEligibleForImpactBadge } from '../utils/EmployerBadgeEligibility.js';
import { componentRanking, markDuplicates, rebucketJobs, scanIndex, type ComponentRanking } from './maintenance.js';
import { JOB_ROW_COLUMNS, type IndexedJobRow, type SearchIndexStore } from './SearchIndexStore.js';
import { getLastIndexWriteMs, getSearchIndex, indexSavedJobs, isIndexBackendRequested } from './searchIndexRuntime.js';
import { readStoredJobs } from '../scraping/db/ScrapedJobsDb.js';
import { BUCKET_RULES_META, storedJobBucket } from './jobDocument.js';
import { LOCATION_SCORING_VERSION } from '../searching/searchDistance/constants.js';

// The server with SEARCH_BACKEND=index: no in-memory job pool. Everything that walked the pool reads
// the search index instead:
//   - a maintenance pass (at startup, after each scrape run) flags duplicates, rebuilds company
//     summaries and suggestions, counts the corpus, and restarts background geocoding, AI and
//     classification from per-company counts
//   - lookups for single jobs, a company's jobs and the Companies tab.

export interface IndexServerHooks {
  searchDebugEnabled: boolean;
  getScrapeLoadDebugStats(): ScrapeLoadDebugStats | null;
  /** A maintenance pass finished: counts, suggestions and companies may have changed. */
  onMaintained(): void;
}

let hooks: IndexServerHooks | null = null;
let ranking: ComponentRanking = componentRanking([]);
let corpus: IndexCorpusSummary | null = null;
let coverage: ServerDebugCoverageStats | null = null;
let promptVersions: string[] = [];
let tagCloud: TagCloudEntry[] = [];
let directory: EmployerDirectory | null = null;
let directoryStore: SearchIndexStore | null = null;
let maintenance: Promise<void> | null = null;
let maintenanceQueued: { reason: string; startBackgroundWork: boolean } | null = null;
let geocodeRunning = false;
// Company summaries and suggestions barely change between passes; rebuilding them is most of a
// pass's work, so it's skipped when they're recent and no job was written since.
const DERIVED_DATA_MAX_AGE_MS = 12 * 60 * 60 * 1000;
// Scrapers write jobs all the time, so "no job written since" never held and every pass (every scrape run, ~30 min)
// rebuilt them, reading all 8.5M rows with suggestions for each: about half the server's time during a pass (2026-10-17).
// Now at most every DERIVED_DATA_MIN_AGE_MS while jobs change, and every DERIVED_DATA_MAX_AGE_MS regardless.
const DERIVED_DATA_MIN_AGE_MS = 2 * 60 * 60 * 1000;
const TAG_CLOUD_SIZE = 500;

function derivedDataIsCurrent(store: SearchIndexStore, duplicatesChanged = false): boolean {
  const builtAtMs = Date.parse(store.getMeta('derived_built_at') ?? '');
  if (!Number.isFinite(builtAtMs)) return false;
  const age = Date.now() - builtAtMs;
  return age < DERIVED_DATA_MAX_AGE_MS && ((getLastIndexWriteMs() < builtAtMs && !duplicatesChanged) || age < DERIVED_DATA_MIN_AGE_MS);
}

/** True once the server runs off the index (SEARCH_BACKEND=index and an index was available at startup). */
export function isIndexServing(): boolean {
  return hooks !== null && isIndexBackendRequested() && getSearchIndex() !== null;
}

function currentStore(): SearchIndexStore | null {
  return getSearchIndex()?.store ?? null;
}

function employerDirectory(): EmployerDirectory | null {
  const store = currentStore();
  if (!store) return null;
  if (!directory || directoryStore !== store) {
    directory = new EmployerDirectory(store);
    directoryStore = store;
  }
  return directory;
}

// The Companies tab's default listing (no words, no place, default weights): its first companies are prepared at startup.
const WARM_COMPANY_PAGE = 60;

/** Suggestions, tag cloud and last counts as stored by the previous maintenance pass or build. */
function loadStoredData(store: SearchIndexStore): void {
  const started = Date.now();
  const stored = readStoredSuggestions(store);
  loadSearchSuggestions(stored.suggestions, stored.spelling);
  tagCloud = topTagCloudEntries(JSON.parse(store.getMeta('tag_cloud') ?? '[]') as TagCloudEntry[], TAG_CLOUD_SIZE);
  const storedCorpus = store.getMeta('corpus_summary');
  if (storedCorpus) corpus = JSON.parse(storedCorpus) as IndexCorpusSummary;
  const companies = employerDirectory();
  companies?.invalidate();
  // Load company summaries now rather than on the first Companies-tab request, then the salary estimates their pages show,
  // then the default listing's first companies' page details (their pay ranges read jobs from disk: a cold first page took
  // ~5 s, 2026-10-07, python/experiments/tools/company_search_profile.mts).
  void companies?.ensureLoaded()
    .then(() => warmSalaryEstimates())
    .then(async () => {
      const started = Date.now();
      await companies.search({ start: 0, end: WARM_COMPANY_PAGE } as EmployerSearchPayload);
      console.log(`[SearchIndex] Companies' first ${WARM_COMPANY_PAGE} ready in ${Date.now() - started}ms.`);
    })
    .catch((error) => console.warn('[SearchIndex] Could not load company summaries:', error));
  console.log(`[SearchIndex] Loaded ${stored.suggestions.length} suggestions and ${tagCloud.length} tag cloud words in ${Date.now() - started}ms.`);
}

/**
 * Switches the server to the index. Returns false (the caller keeps the in-memory pool) when
 * SEARCH_BACKEND isn't "index" or no index has been built.
 */
export function startIndexServer(serverHooks: IndexServerHooks, componentNames: readonly string[]): boolean {
  if (!isIndexBackendRequested()) return false;
  const index = getSearchIndex();
  if (!index) {
    console.warn('[SearchIndex] SEARCH_BACKEND=index but no search index is built (npm run search-index:build); using the in-memory job pool.');
    return false;
  }
  hooks = serverHooks;
  ranking = componentRanking(componentNames);
  loadStoredData(index.store);
  onEmployerSaved((employer) => directory?.refreshEmployer(employer));
  onBackgroundGeocodeComplete(() => {
    geocodeRunning = false;
    // New coordinates change company locations and coverage; don't restart geocoding for what's left.
    void runIndexMaintenance('geocoding finished', { startBackgroundWork: false });
  });
  return true;
}

/** Runs a maintenance pass (one at a time; a request during a pass runs once more afterwards). */
export function runIndexMaintenance(reason: string, options: { startBackgroundWork?: boolean } = {}): Promise<void> {
  const request = { reason, startBackgroundWork: options.startBackgroundWork !== false };
  if (maintenance) {
    maintenanceQueued = maintenanceQueued
      ? { reason: request.reason, startBackgroundWork: maintenanceQueued.startBackgroundWork || request.startBackgroundWork }
      : request;
    return maintenance;
  }
  maintenance = (async () => {
    let next: typeof request | null = request;
    while (next) {
      try {
        await maintainOnce(next.reason, next.startBackgroundWork);
      } catch (error) {
        console.error(`[SearchIndex] Maintenance (${next.reason}) failed:`, error);
      }
      next = maintenanceQueued;
      maintenanceQueued = null;
    }
  })().finally(() => {
    maintenance = null;
  });
  return maintenance;
}

/**
 * Rows indexed before the seniority filter get their level from their titles, in batches with the event loop free
 * between them (about a minute for five million rows, once). New and updated rows get theirs when written.
 */
async function backfillSeniority(store: SearchIndexStore): Promise<void> {
  if (store.seniorityBackfilled()) return;
  const started = Date.now();
  let rows = 0;
  for (let read = store.backfillSeniority(); read > 0; read = store.backfillSeniority()) {
    rows += read;
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
  console.log(`[SearchIndex] Seniority worked out for ${rows} indexed rows in ${Date.now() - started}ms.`);
}

/**
 * Rows whose content hash was set to 0 to have them rebuilt (after a fix to how stored jobs are indexed: 2026-10-06, the
 * title repair had shown 36,542 TaiwanJobs ads as "Jobdetail") are rebuilt from their stored jobs here, each keeping when
 * it was last seen: a source's next save rebuilds only the jobs it still lists. 500 at a time, the event loop free
 * between them; a row whose stored job is gone stays as it is.
 */
async function rebuildResetRows(store: SearchIndexStore): Promise<void> {
  // Found through jobs_reset_for_rebuild (SearchIndexStore), not a table scan.
  const rows = store.db.prepare(`SELECT c.name AS component, j.job_key AS jobKey, j.seen_ms AS seenMs, j.rid AS rid FROM jobs j JOIN components c ON c.id = j.component_id
    WHERE j.content_hash = 0 LIMIT 50000`).all() as Array<{ component: string; jobKey: string; seenMs: number; rid: number }>;
  if (rows.length === 0) return;
  const started = Date.now();
  const byComponent = new Map<string, Array<{ jobKey: string; seenMs: number }>>();
  for (const row of rows) byComponent.set(row.component, [...(byComponent.get(row.component) ?? []), row]);
  let rebuilt = 0;
  for (const [component, entries] of byComponent) {
    for (let start = 0; start < entries.length; start += 500) {
      const chunk = entries.slice(start, start + 500);
      const seen = new Map(chunk.map((entry) => [entry.jobKey, entry.seenMs]));
      const bySeen = new Map<number, ScrapedJob[]>();
      for (const { jobKey, job } of readStoredJobs(component, chunk.map((entry) => entry.jobKey))) {
        const seenMs = seen.get(jobKey)!;   // the index's own last sighting, kept
        bySeen.set(seenMs, [...(bySeen.get(seenMs) ?? []), job]);
      }
      for (const [seenMs, jobs] of bySeen) {
        await indexSavedJobs(component, jobs, seenMs);
        rebuilt += jobs.length;
      }
      await new Promise<void>((resolve) => setImmediate(resolve));
    }
  }
  // Rows still at 0 (their stored job gone, or keyed otherwise now) aren't tried again: 1 is no job's hash either, so a
  // real change still rebuilds them.
  const left = store.db.prepare('UPDATE jobs SET content_hash = 1 WHERE content_hash = 0 AND rid IN (SELECT value FROM json_each(?))')
    .run(JSON.stringify(rows.map((row) => row.rid))).changes;
  console.log(`[SearchIndex] Rebuilt ${rebuilt} of ${rows.length} reset row(s) from their stored jobs in ${Date.now() - started}ms (${left} left as they were).`);
}

/**
 * Rows indexed before the index kept pay (2026-10-17) get it from their stored postings' pay fields (loadStoredPay),
 * 5,000 at a time with the event loop free between batches; resumable (meta pay_backfill_rid). New and updated rows get
 * theirs when written. Until a row is reached, its job is scored on its estimate as before.
 */
async function backfillPay(store: SearchIndexStore): Promise<void> {
  if (store.payBackfilled()) return;
  const started = Date.now();
  let rows = 0;
  let withPay = 0;
  for (let batch = store.payBackfillRows(5_000); ; batch = store.payBackfillRows(5_000)) {
    if (batch.length === 0) {
      store.storePay([], null);
      break;
    }
    const pay = loadStoredPay(batch);
    const updates = batch.flatMap((row) => {
      const found = pay.get(`${row.componentName}\u0000${row.jobKey}`);
      return found && (found.payMin !== null || found.payMax !== null) ? [{ rid: row.rid, ...found }] : [];
    });
    store.storePay(updates, batch[batch.length - 1].rid);
    rows += batch.length;
    withPay += updates.length;
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
  console.log(`[SearchIndex] Pay filled for ${withPay} of ${rows} indexed rows in ${Date.now() - started}ms.`);
}

async function maintainOnce(reason: string, startBackgroundWork: boolean): Promise<void> {
  const index = getSearchIndex();
  if (!index || !hooks) return;
  const started = Date.now();
  await rebucketIfRulesChanged(index.store);
  await backfillSeniority(index.store);
  await backfillPay(index.store);
  await rebuildResetRows(index.store);
  const duplicates = await markDuplicates(index.store, ranking);
  // Score-only records for everything but debug coverage, which reports on the summary texts too.
  const memo: EmployerMemo = new Map();
  const fullMemo: EmployerMemo = new Map();
  const derived = derivedDataIsCurrent(index.store, duplicates.changed > 0) ? null : new DerivedDataCollector();
  const corpusCollector = new CorpusCollector();
  const queue = new EmployerQueueCollector(ranking);
  const geocode = new GeocodeCollector(memo);
  const coverageCollector = hooks.searchDebugEnabled ? new CoverageCollector(fullMemo) : null;
  const scan = await scanIndex(index.store, [...(derived ? [derived] : []), corpusCollector, queue, geocode, ...(coverageCollector ? [coverageCollector] : [])]);
  const derivedSummary = derived ? await derived.builder.write(index.store) : null;
  corpus = corpusCollector.summary();
  index.store.setMeta('corpus_summary', JSON.stringify(corpus));
  if (derivedSummary) loadStoredData(index.store);
  if (coverageCollector) {
    coverage = computeWeightedServerDebugCoverageStats(coverageCollector, hooks.getScrapeLoadDebugStats() ?? buildScrapeLoadDebugStats([]));
    const versions = new Set<string>();
    coverageCollector.forEach((job) => versions.add(String(job.scrapedEmployer?.promptVersion ?? '').trim() || '1.0'));
    promptVersions = [...versions].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));
  }
  console.log(
    `[SearchIndex] Maintenance (${reason}) in ${Date.now() - started}ms: ${corpus.totalJobs} jobs (${corpus.staleJobs} stale), ` +
    `${corpus.totalEmployers} companies, ${corpus.totalSources} sources; duplicates: ${duplicates.urlDuplicates} same-URL, ` +
    `${duplicates.relistings} re-listings (${duplicates.changed} changed, ${duplicates.mode}${duplicates.fullBecause ? `: ${duplicates.fullBecause}` : ''}, ${duplicates.ms}ms); scan ${scan.rows} rows in ${scan.ms}ms; ` +
    (derivedSummary
      ? `rebuilt ${derivedSummary.employers} company summaries and ${derivedSummary.suggestions} suggestions.`
      : 'company summaries and suggestions were current.'),
  );
  hooks.onMaintained();
  if (startBackgroundWork) startBackgroundWorkFrom(queue, geocode, memo);
}

// Country detection changed since the index's jobs were bucketed: move the ones it now places elsewhere.
async function rebucketIfRulesChanged(store: SearchIndexStore): Promise<void> {
  if (store.getMeta(BUCKET_RULES_META) === LOCATION_SCORING_VERSION) return;
  const memo: EmployerMemo = new Map();
  const summary = await rebucketJobs(store, (row) => storedJobBucket(row, resolveRankingEmployer(row.company, memo)));
  store.setMeta(BUCKET_RULES_META, LOCATION_SCORING_VERSION);
  console.log(`[SearchIndex] Location rules ${LOCATION_SCORING_VERSION}: moved ${summary.moved} of ${summary.checked} job(s) to their country's bucket in ${summary.ms}ms.`);
}

function startBackgroundWorkFrom(queue: EmployerQueueCollector, geocode: GeocodeCollector, memo: EmployerMemo): void {
  const locations = geocode.result();
  if (shouldRunBackgroundGeocodeInCurrentEnv() && !geocodeRunning && locations.length > 0) {
    geocodeRunning = true;
    console.log(`[SearchIndex] Geocoding ${locations.length} location(s) without coordinates.`);
    startBackgroundGeocodeJobs(locations);
  }

  const companies = queue.result().map((entry) => ({ entry, employer: resolveRankingEmployer(entry.employerName, memo) }));
  // 9.14.0: no separate classification pass; the main call answers the organisation type (EmployerImpactCategoryStore.ts).
  if (shouldRunBackgroundAiInCurrentEnvironment()) {
    startBackgroundAiEnrichmentForEmployers(companies.map(({ entry, employer }) => ({
      employerName: entry.employerName,
      jobCount: entry.jobCount,
      title: entry.title,
      employer,
      // Loaded when its turn comes, with the employer record as it is then.
      loadJob: () => loadFullJobs([entry.representative]).values().next().value ?? null,
    })));
  } else {
    console.log('[BackgroundAI] Skipped AI enrichment in current environment.');
  }
}

export function getIndexCorpusSummary(): ServerJobCorpusSummary {
  return { totalJobs: corpus?.totalJobs ?? 0, totalEmployers: corpus?.totalEmployers ?? 0, totalSources: corpus?.totalSources ?? 0 };
}

export function getIndexCoverageStats(): ServerDebugCoverageStats | null {
  return coverage;
}

export function getIndexPromptVersions(): string[] {
  return promptVersions;
}

export function getIndexTagCloud(): TagCloudEntry[] {
  return tagCloud;
}

export async function searchIndexedEmployers(payload: EmployerSearchPayload): Promise<EmployerSearchResult> {
  return employerDirectory()?.search(payload) ?? { matched: [], size: 0 };
}

export async function getIndexedEmployerRecord(companyName: string): Promise<EmployerRecord | null> {
  return (await employerDirectory()?.record(companyName)) ?? null;
}

function lightJobs(store: SearchIndexStore, rows: IndexedJobRow[]): ScrapedJob[] {
  const memo: EmployerMemo = new Map();
  return rows.map((row) => lightJobFromRow(store, row, memo));
}

/** The indexed job with this URL (the earliest-declared component's copy), as a light job. */
export function findIndexedJobByUrl(sourceUrl: string): ScrapedJob | null {
  const store = currentStore();
  const url = sourceUrl.trim().toLowerCase();
  if (!store || !url) return null;
  const rows = store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE job_key = ? ORDER BY dup`).all(`url:${url}`) as IndexedJobRow[];
  rows.sort((a, b) => a.dup - b.dup || ranking.declarationRank(store.componentNameOf(a.component_id) ?? '') - ranking.declarationRank(store.componentNameOf(b.component_id) ?? ''));
  return rows.length > 0 ? lightJobs(store, rows.slice(0, 1))[0] : null;
}

/** A job by exact title and company (debug re-roll without a URL), as a light job. */
export function findIndexedJobByTitle(title: string, companyName: string): ScrapedJob | null {
  const store = currentStore();
  if (!store) return null;
  const row = store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE employer_key = ? AND title = ? AND dup = 0 LIMIT 1`)
    .get(companyName.trim().toLowerCase(), title) as IndexedJobRow | undefined;
  return row ? lightJobs(store, [row])[0] : null;
}

/** Every kept job of a company (exact name, case-insensitive), as light jobs. */
/** A company's jobs (light), optionally only those matching every word of `query` (searching within an employer's page). */
export function indexedCompanyJobs(companyName: string, limit = Number.MAX_SAFE_INTEGER, query = ''): ScrapedJob[] {
  const index = getSearchIndex();
  const key = companyName.trim().toLowerCase();
  if (!index || !key) return [];
  const rows = index.store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE employer_key = ? AND dup = 0 ORDER BY rid LIMIT ?`).all(key, limit) as IndexedJobRow[];
  return lightJobs(index.store, query.trim() ? index.query.rowsMatchingEveryWord(query, rows) : rows);
}
