import { isTestPosting } from '../core/TestPostings.js';
import path from 'node:path';
import { existsSync, promises as fs, renameSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { DatabaseSync } from 'node:sqlite';

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { repairGenericCachedJobTitles } from '../miscScrapers/CacheJobTitleRepair.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { getJobStalenessPolicy, isStaleScrapedJob } from '../core/JobStaleness.js';
import { compactDescriptionText } from '../core/ScrapeDescriptionUtils.js';
import { SEARCH_INDEX_FILE } from '../../searchIndex/searchIndexPaths.js';
import {
  recordDatabaseRead,
  recordHybridCacheFlow,
  recordDatabaseWrite,
  registerDatabasePath,
} from '../../utils/CacheIoTelemetry.js';
import { CACHE_DB_FILE } from '../../database/CacheDatabase.js';
import { decodeLegacyCachePayload } from '../../utils/LegacyCacheDecode.js';
import { isSqlOnlyCacheLoadingEnabled } from '../../utils/SqlOnlyCacheLoading.js';
import { enrichScrapedJob, reenrichScrapedJob } from '../core/JobEnrichment.js';
import { stripContactDetails } from '../core/ContactDetails.js';
import { repairMojibake } from '../core/TextRepair.js';
import { getBlockedSource } from '../core/SourceCompliance.js';
import { refusalReasons } from '../core/pageSignals/PageSignalsStore.js';
import { renamedEmployerJob } from '../core/EmployerRenames.js';
import { withCleanedEmployerName } from '../core/EmployerNamePrefix.js';
import { middlemanFreeJob } from '../core/MiddlemanEmployers.js';
import { checkAtOpen, checkFailedMarker, scheduleBackgroundFullCheck } from './ScrapedJobsDbCheck.js';
import { refuseLiveDatabase } from '../../database/liveDatabaseGuard.js';

export const DEFAULT_CACHE_TTL_MS = 7 * 24 * 60 * 60 * 1000;
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const CACHE_DIR = path.resolve(moduleDir, '../../../cache');
// SCRAPED_JOBS_DB_FILE_FOR_TESTS: a test's own temp jobs database (server tests once wrote the live one).
const LIVE_SCRAPED_JOBS_DB_FILE = path.join(CACHE_DIR, 'scraped_jobs.sqlite');
const SCRAPED_JOBS_DB_FILE = process.env.SCRAPED_JOBS_DB_FILE_FOR_TESTS?.trim() || LIVE_SCRAPED_JOBS_DB_FILE;

registerDatabasePath(SCRAPED_JOBS_DB_FILE, 'sqlite', CACHE_DB_FILE);

let cacheDb: DatabaseSync | null = null;
let hasLoggedCacheAggregateSummary = false;

function isDatabaseMalformedError(error: unknown): boolean {
  if (!(error instanceof Error)) {
    return false;
  }
  const errcode = (error as { errcode?: unknown }).errcode;
  const message = String(error.message || '').toLowerCase();
  return errcode === 11 || message.includes('malformed') || message.includes('database disk image');
}

function quarantineCorruptDatabaseFiles(): void {
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  for (const suffix of ['', '-wal', '-shm']) {
    const src = `${SCRAPED_JOBS_DB_FILE}${suffix}`;
    const dest = `${SCRAPED_JOBS_DB_FILE}.corrupt-${stamp}${suffix}`;
    try {
      renameSync(src, dest);
    } catch {
      // Missing files (e.g. no WAL yet) are fine.
    }
  }
  console.error(
    `[ScrapedJobsDb] Database disk image is malformed; quarantined cache DB to scraped_jobs.sqlite.corrupt-${stamp}* and rebuilt a fresh cache. Legacy JSON caches will re-hydrate on demand.`,
  );
}

function openCacheDb(): DatabaseSync {
  refuseLiveDatabase(SCRAPED_JOBS_DB_FILE, LIVE_SCRAPED_JOBS_DB_FILE);
  const db = new DatabaseSync(SCRAPED_JOBS_DB_FILE);
  db.exec('PRAGMA journal_mode = WAL;');
  db.exec('PRAGMA synchronous = NORMAL;');
  db.exec('PRAGMA temp_store = MEMORY;');
  db.exec('PRAGMA busy_timeout = 5000;');
  db.exec(`
    CREATE TABLE IF NOT EXISTS scraped_jobs (
      component_name TEXT NOT NULL,
      job_key TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      updated_at_ms INTEGER NOT NULL,
      PRIMARY KEY(component_name, job_key)
    );

    CREATE INDEX IF NOT EXISTS idx_scraped_jobs_component
    ON scraped_jobs(component_name);

    CREATE TABLE IF NOT EXISTS component_cache_state (
      component_name TEXT PRIMARY KEY,
      updated_at_ms INTEGER NOT NULL
    );
  `);
  migrateLastSeenColumn(db);
  return db;
}

// last_seen_at_ms records the latest scrape that returned the row, so closed
// postings can age out. NULL (rows from before this column) falls back to updated_at_ms.
function migrateLastSeenColumn(db: DatabaseSync): void {
  const columns = db.prepare('PRAGMA table_info(scraped_jobs)').all() as Array<{ name: string }>;
  if (!columns.some((column) => column.name === 'last_seen_at_ms')) {
    db.exec('ALTER TABLE scraped_jobs ADD COLUMN last_seen_at_ms INTEGER;');
    console.log('[ScrapedJobsDb] Added last_seen_at_ms column to scraped_jobs.');
  }
}

function getCacheDb(): DatabaseSync {
  if (cacheDb) {
    return cacheDb;
  }

  const db = openCacheDb();
  let backgroundCheck = false;
  try {
    // Canary probe: this is the first query startup runs; corruption surfaces here. A quick probe, then the full count
    // in the background (ScrapedJobsDbCheck.ts: the count took 4.2-5.4 s of each start, 2026-10-17).
    backgroundCheck = checkAtOpen(db, SCRAPED_JOBS_DB_FILE).backgroundCheck;
  } catch (error) {
    if (!isDatabaseMalformedError(error)) {
      throw error;
    }
    try {
      db.close();
    } catch {
      // Ignore close failures on a corrupt handle.
    }
    quarantineCorruptDatabaseFiles();
    rmSync(checkFailedMarker(SCRAPED_JOBS_DB_FILE), { force: true });
    cacheDb = openCacheDb();
    return cacheDb;
  }

  cacheDb = db;
  if (backgroundCheck) scheduleBackgroundFullCheck(SCRAPED_JOBS_DB_FILE);
  return db;
}

function logScrapedJobCacheAggregateSummary(label: string): void {
  // Counts only: parsing every payload here took minutes and gigabytes once the corpus passed a million rows. Even counting
  // 8 million rows held each start ~9 s (2026-10-17): only with LOG_STARTUP_CACHE_SUMMARY=true, in one pass.
  if (process.env.LOG_STARTUP_CACHE_SUMMARY !== 'true') return;
  try {
    const db = getCacheDb();
    const componentSummary = db.prepare(
      'SELECT component_name, COUNT(*) AS count FROM scraped_jobs GROUP BY component_name ORDER BY count DESC',
    ).all() as Array<{ component_name: string; count: number }>;
    const totalRows = componentSummary.reduce((sum, entry) => sum + Number(entry.count), 0);
    const topComponents = componentSummary.slice(0, 10).map((entry) => `${entry.component_name}=${entry.count}`).join(', ');

    console.log(
      `[CacheAggregate] ${label}: totalRows=${totalRows} distinctComponents=${componentSummary.length} topComponents=${topComponents}`,
    );
  } catch (error) {
    console.warn(`[CacheAggregate] ${label}: failed to summarize scraped job cache: ${String(error)}`);
  }
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function buildLegacyCachePattern(componentName: string): RegExp {
  return new RegExp(`^${escapeRegExp(componentName)}(?:_(\\d+))?\\.json$`);
}

function parseShardOrder(fileName: string): number {
  const shardMatch = fileName.match(/_(\d+)\.json$/);
  if (!shardMatch) {
    return 0;
  }

  const parsed = Number(shardMatch[1]);
  return Number.isFinite(parsed) ? parsed : Number.MAX_SAFE_INTEGER;
}

function toScrapedJobs(value: unknown): ScrapedJob[] {
  return Array.isArray(value) ? (value as ScrapedJob[]) : [];
}

function dedupeJobsByKey(jobs: ScrapedJob[]): ScrapedJob[] {
  const mergedByKey = new Map<string, ScrapedJob>();
  for (const job of jobs) {
    mergedByKey.set(buildScrapedJobKey(job), job);
  }
  return Array.from(mergedByKey.values());
}

interface WriteCacheOptions {
  writeMode?: 'direct' | 'hydrate';
  /** Stamp component_cache_state so the component counts as fresh until its TTL passes. */
  markFresh?: boolean;
  /** These jobs came from a live scrape: refresh existing rows' payload and last_seen_at_ms. */
  seenInScrape?: boolean;
}

// A save's jobs are prepared and written this many at a time, with the event loop free between chunks (2026-10-06: EURES's
// save of 473,926 jobs blocked the server for 102 s while they were prepared and 112 s in one transaction;
// python/experiments/tools/save_profile.mts). 500, not 2,000 (2026-10-07): a chunk of rewritten EURES rows held the loop
// 1.3-1.6 s at a time (a CPU profile: writeSaveChunk), and searches waited behind it.
const SAVE_CHUNK = 500;
// An existing row whose payload is unchanged is rewritten only when its last-seen time is this old: staleness is counted
// in days (HelloWork's unlisting in 3), and 98% of re-scraped EURES jobs come back unchanged, so rewriting every row wrote
// about 1 GB per EURES save (2.1 KB a row). The search index moves its last-seen times on the same window (SEEN_REFRESH_MS).
const SEEN_REFRESH_MS = 6 * 60 * 60 * 1000;

function yieldToEventLoop(): Promise<void> {
  return new Promise<void>((resolve) => setImmediate(resolve));
}

/** Text garbled upstream (UTF-8 read as Windows-1252: "Â£22 - Â£24 per hour") put back, for every source as it's saved:
 * RemoteOK's postings didn't pass through PortalIngestionUtils' repair, so their pay stayed unread (2026-10-06). */
// A hand-made rename for the name as the source sent it wins; otherwise the name loses its board artefacts (an entity or
// company number, a stray '. ': EmployerNamePrefix.ts) and the renames apply to the cleaned name.
function renamedOrCleanedEmployerJob(componentName: string, job: ScrapedJob): ScrapedJob {
  const renamed = renamedEmployerJob(componentName, job);
  if (renamed !== job) return renamed;
  const cleaned = withCleanedEmployerName(componentName, job);
  return cleaned === job ? job : renamedEmployerJob(componentName, cleaned);
}

function withRepairedText(job: ScrapedJob): ScrapedJob {
  let changed: Partial<ScrapedJob> | null = null;
  for (const field of ['name', 'company_name', 'location', 'description'] as const) {
    const value = job[field];
    if (typeof value !== 'string') continue;
    const repaired = repairMojibake(value);
    if (repaired !== value) changed = { ...(changed ?? {}), [field]: repaired };
  }
  return changed ? { ...job, ...changed } : job;
}

// A posting date more than a day ahead is a closing date or a placeholder a source sent in its place (Taleo's "2046-01-01",
// 2026-10-06), and it ranked the job freshest on the site for years: such a job is dated as an undated one is
// (normalizeJobsWithCoordinates: when it is saved).
const FUTURE_POSTED_SLACK_MS = 24 * 60 * 60 * 1000;

export function withoutFuturePostedDate(job: ScrapedJob, nowMs = Date.now()): ScrapedJob {
  const postedMs = Date.parse(String(job.posted ?? ''));
  if (!Number.isFinite(postedMs) || postedMs <= nowMs + FUTURE_POSTED_SLACK_MS) return job;
  return { ...job, posted: new Date(nowMs).toISOString() };
}

function withoutContactDetails(job: ScrapedJob): ScrapedJob {
  if (typeof job.description !== 'string') return job;
  const description = stripContactDetails(job.description);
  return description === job.description ? job : { ...job, description };
}

async function writeCacheWithTimestamp(
  componentName: string,
  jobs: ScrapedJob[],
  updatedAtMs: number,
  options: WriteCacheOptions = {},
): Promise<void> {
  const { writeMode = 'direct', markFresh = false, seenInScrape = false } = options;
  const db = getCacheDb();
  recordDatabaseWrite(SCRAPED_JOBS_DB_FILE);
  recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, writeMode === 'hydrate' ? 'db-hydrate-write' : 'db-direct-write');

  if (getBlockedSource(componentName)) {
    console.warn(`[ScrapedJobsDb] Not saving ${jobs.length} job(s) for ${componentName}: it's a blocked source (SourceCompliance.ts).`);
    return;
  }
  // Jobs of employers we leave out, and jobs whose page asked not to be in search, aren't saved again
  // (pageSignals/PageSignalsStore.ts).
  const refused = new Map<ScrapedJob, 'employer' | 'page'>();
  for (let start = 0; start < jobs.length; start += SAVE_CHUNK) {
    if (start > 0) await yieldToEventLoop();
    for (const [job, reason] of refusalReasons(componentName, jobs.slice(start, start + SAVE_CHUNK))) refused.set(job, reason);
  }
  if (refused.size > 0) {
    const fromEmployers = [...refused.values()].filter((reason) => reason === 'employer').length;
    console.log(`[ScrapedJobsDb] Not saving ${refused.size} job(s) for ${componentName}: ${fromEmployers} from employers we leave out, ${refused.size - fromEmployers} whose pages ask not to be in search.`);
  }
  // Salary and meta tags are added as jobs are saved, so every source gets them; recruiters' emails
  // and phone numbers are taken out (see ContactDetails.ts).
  // Employers two organisations share a name with are named apart (data/employer-renames.txt, EmployerRenames.ts), and
  // jobs a job board or agency passed on are filed under the employer the ad names, not the middleman (data/middlemen.txt).
  // Employers' test postings aren't open jobs (TestPostings.ts).
  const tests = jobs.filter((job) => isTestPosting(job.name));
  if (tests.length > 0) console.log(`[ScrapedJobsDb] Not saving ${tests.length} test posting(s) for ${componentName} ("${String(tests[0].name).slice(0, 60)}").`);
  const pageDescription = db.prepare(`SELECT json_extract(payload_json, '$.description') AS description FROM scraped_jobs
    WHERE component_name = ? AND job_key = ? AND json_extract(payload_json, '$.description_source') = 'job page'`);
  const storedPageDescription = (component: string, jobKey: string) =>
    (pageDescription.get(component, jobKey) as { description?: string } | undefined)?.description;
  const keptJobs = dedupeJobsByKey(jobs.filter((job) => !refused.has(job) && !isTestPosting(job.name)));
  const dedupedJobs: ScrapedJob[] = [];
  for (let start = 0; start < keptJobs.length; start += SAVE_CHUNK) {
    if (start > 0) await yieldToEventLoop();
    for (const job of keptJobs.slice(start, start + SAVE_CHUNK)) {
      const named = middlemanFreeJob(componentName, renamedOrCleanedEmployerJob(componentName, withRepairedText(job)));
      dedupedJobs.push(withoutFuturePostedDate(withoutContactDetails(enrichScrapedJob(withPageDescription(componentName, named, storedPageDescription)))));
    }
  }

  console.log(
    `[ScrapedJobsDb] Saving component=${componentName} mode=${writeMode} ` +
    `incoming=${jobs.length} deduped=${dedupedJobs.length} strategy=${seenInScrape ? 'upsert-seen-rows' : 'insert-new-rows-only'} markFresh=${markFresh}`,
  );

  // One transaction per chunk: a save that stops part way has saved its earlier chunks (each row stands alone), and the
  // component is marked fresh only with its last chunk.
  const totals = { existing: 0, inserted: 0, touched: 0, unchanged: 0 };
  const savedJobs: ScrapedJob[] = [];
  const chunks = Math.max(1, Math.ceil(dedupedJobs.length / SAVE_CHUNK));
  for (let chunk = 0; chunk < chunks; chunk += 1) {
    if (chunk > 0) await yieldToEventLoop();
    const result = await writeSaveChunk(db, componentName, dedupedJobs.slice(chunk * SAVE_CHUNK, (chunk + 1) * SAVE_CHUNK), updatedAtMs, {
      seenInScrape,
      markFresh: markFresh && chunk === chunks - 1,
    });
    totals.existing += result.existing;
    totals.inserted += result.inserted;
    totals.touched += result.touched;
    totals.unchanged += result.unchanged;
    savedJobs.push(...result.savedJobs);
  }
  console.log(
    `[ScrapedJobsDb] Saved component=${componentName} mode=${writeMode} ` +
    `existing=${totals.existing} (of this save) inserted=${totals.inserted} touched=${totals.touched} unchanged=${totals.unchanged} updatedAtMs=${updatedAtMs}`,
  );
  await indexSavedJobsIfBuilt(componentName, savedJobs, updatedAtMs);
}

/** One chunk of a save in its own transaction (exported for its test, on a database of its own). */
export async function writeSaveChunk(
  db: DatabaseSync,
  componentName: string,
  jobs: ScrapedJob[],
  updatedAtMs: number,
  options: { seenInScrape: boolean; markFresh: boolean },
): Promise<{ existing: number; inserted: number; touched: number; unchanged: number; savedJobs: ScrapedJob[] }> {
  const maxAttempts = 5;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    let transactionOpened = false;
    try {
      db.exec('BEGIN IMMEDIATE;');
      transactionOpened = true;

      // Only add net-new job_keys; existing rows are left untouched to avoid a full delete+reinsert on every checkpoint.
      // Only this save's keys are looked up (2026-10-06: reading every key of the component on each save, 1.4M for EURES,
      // blocked the server for seconds per page saved).
      const existingKeys = new Set<string>();
      const existingKeyQuery = db.prepare(
        'SELECT job_key FROM scraped_jobs WHERE component_name = ? AND job_key IN (SELECT value FROM json_each(?))',
      );
      const saveKeys = [...new Set(jobs.map((job) => buildScrapedJobKey(job)))];
      for (const row of existingKeyQuery.all(componentName, JSON.stringify(saveKeys)) as Array<{ job_key: string }>) {
        existingKeys.add(row.job_key);
      }

      const insertStmt = db.prepare(`
        INSERT INTO scraped_jobs (component_name, job_key, payload_json, updated_at_ms, last_seen_at_ms)
        VALUES (?, ?, ?, ?, ?)
      `);
      // An unchanged payload seen within SEEN_REFRESH_MS is left as it is.
      const touchStmt = db.prepare(`
        UPDATE scraped_jobs SET payload_json = ?, last_seen_at_ms = ?
        WHERE component_name = ? AND job_key = ? AND (payload_json IS NOT ? OR COALESCE(last_seen_at_ms, 0) <= ?)
      `);

      let inserted = 0;
      let touched = 0;
      let unchanged = 0;
      const savedJobs: ScrapedJob[] = [];
      for (const job of jobs) {
        const jobKey = buildScrapedJobKey(job);
        const payload = JSON.stringify(job);
        if (existingKeys.has(jobKey)) {
          if (options.seenInScrape) {
            // Fresh payload picks up edits (and fixed fields like company names) for still-open roles.
            const changes = Number(touchStmt.run(payload, updatedAtMs, componentName, jobKey, payload, updatedAtMs - SEEN_REFRESH_MS).changes ?? 0);
            if (changes > 0) touched += 1;
            else unchanged += 1;
            savedJobs.push(job);
          }
          continue;
        }
        insertStmt.run(componentName, jobKey, payload, updatedAtMs, updatedAtMs);
        inserted += 1;
        savedJobs.push(job);
      }

      if (options.markFresh) {
        const upsertStateStmt = db.prepare(`
          INSERT INTO component_cache_state(component_name, updated_at_ms)
          VALUES (?, ?)
          ON CONFLICT(component_name)
          DO UPDATE SET updated_at_ms = excluded.updated_at_ms
        `);
        upsertStateStmt.run(componentName, updatedAtMs);
      }

      db.exec('COMMIT;');
      return { existing: existingKeys.size, inserted, touched, unchanged, savedJobs };
    } catch (error) {
      if (transactionOpened) {
        try {
          db.exec('ROLLBACK;');
        } catch {
          // Ignore rollback errors from transactions that never opened fully.
        }
      }

      if (isDatabaseLockedError(error) && attempt < maxAttempts) {
        await delay(125 * attempt);
        continue;
      }

      throw error;
    }
  }
  throw new Error(`[ScrapedJobsDb] ${componentName}: save chunk not written after ${maxAttempts} attempts`);
}

// Jobs just saved go into the search index too, once one has been built (see src/searchIndex).
async function indexSavedJobsIfBuilt(componentName: string, jobs: ScrapedJob[], seenMs: number): Promise<void> {
  if (jobs.length === 0 || !existsSync(SEARCH_INDEX_FILE)) return;
  try {
    const { indexSavedJobs } = await import('../../searchIndex/searchIndexRuntime.js');
    await indexSavedJobs(componentName, jobs, seenMs);
  } catch (error) {
    console.warn(`[ScrapedJobsDb] Search index update failed for ${componentName}:`, error);
  }
}

function isDatabaseLockedError(error: unknown): boolean {
  if (!(error instanceof Error)) {
    return false;
  }
  const message = String(error.message || '').toLowerCase();
  return message.includes('database is locked') || message.includes('database is busy');
}

function readComponentJobsFromSqlite(componentName: string): ScrapedJob[] | null {
  const db = getCacheDb();
  const stalenessPolicy = getJobStalenessPolicy();
  const nowMs = Date.now();
  const rows = db.prepare(
    `SELECT payload_json, COALESCE(last_seen_at_ms, updated_at_ms) AS seen_at_ms
     FROM scraped_jobs
     WHERE component_name = ? AND COALESCE(last_seen_at_ms, updated_at_ms) >= ?
     ORDER BY rowid ASC`,
  ).all(componentName, stalenessPolicy ? nowMs - stalenessPolicy.unseenAfterMs : 0) as Array<{ payload_json: string; seen_at_ms: number }>;

  if (!Array.isArray(rows) || rows.length === 0) {
    recordDatabaseRead(SCRAPED_JOBS_DB_FILE, false);
    recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'db-read-miss');
    console.log(`[CacheRead] ${componentName}: dbRows=0 uniqueJobs=0`);
    return null;
  }

  const jobs: ScrapedJob[] = [];
  let staleCount = 0;
  for (const row of rows) {
    try {
      const job = JSON.parse(String(row.payload_json ?? '{}')) as ScrapedJob;
      if (stalenessPolicy && isStaleScrapedJob(job, Number(row.seen_at_ms), stalenessPolicy, nowMs)) {
        staleCount += 1;
        continue;
      }
      if (typeof job.description === 'string') {
        job.description = compactDescriptionText(job.description);
      }
      jobs.push(job);
    } catch {
      // Skip malformed rows and keep the rest of the cache usable.
    }
  }
  if (staleCount > 0) {
    console.log(`[CacheRead] ${componentName}: skipped ${staleCount} stale posting(s) (old and not seen in a recent scrape).`);
  }

  if (jobs.length === 0) {
    recordDatabaseRead(SCRAPED_JOBS_DB_FILE, false);
    recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'db-read-miss');
    console.log(`[CacheRead] ${componentName}: dbRows=${rows.length} parsedJobs=0 uniqueJobs=0`);
    return null;
  }

  recordDatabaseRead(SCRAPED_JOBS_DB_FILE, true);
  recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'db-read-hit');

  const repaired = repairGenericCachedJobTitles(componentName, jobs);
  const uniqueJobs = dedupeJobsByKey(repaired.jobs);
  console.log(
    `[CacheRead] ${componentName}: dbRows=${rows.length} parsedJobs=${jobs.length} uniqueJobs=${uniqueJobs.length} afterCollapse=${uniqueJobs.length}`,
  );

  if (repaired.correctedCount > 0) {
    console.log(`[CacheRepair] ${componentName}: corrected ${repaired.correctedCount} generic cached job titles`);
  }

  return uniqueJobs;
}

async function readLegacyCache(componentName: string): Promise<{ jobs: ScrapedJob[]; updatedAtMs: number | null } | null> {
  let fileNames: string[] = [];
  try {
    fileNames = await fs.readdir(CACHE_DIR);
  } catch {
    return null;
  }

  const pattern = buildLegacyCachePattern(componentName);
  const legacyFiles = fileNames
    .filter((name) => pattern.test(name))
    .sort((a, b) => parseShardOrder(a) - parseShardOrder(b));

  if (legacyFiles.length === 0) {
    return null;
  }

  const legacyJobs: ScrapedJob[] = [];
  let latestMtimeMs = 0;

  for (const fileName of legacyFiles) {
    const filePath = path.join(CACHE_DIR, fileName);

    try {
      const raw = await fs.readFile(filePath, 'utf8');
      const parsed = JSON.parse(decodeLegacyCachePayload(raw)) as unknown;
      const shardJobs = toScrapedJobs(parsed);
      for (const job of shardJobs) {
        legacyJobs.push(job);
      }

      const stat = await fs.stat(filePath).catch(() => null);
      if (stat && Number.isFinite(stat.mtimeMs)) {
        latestMtimeMs = Math.max(latestMtimeMs, stat.mtimeMs);
      }
    } catch (error) {
      console.warn(`[ScrapedJobsDb] Failed reading legacy cache shard ${fileName}: ${String(error)}`);
    }
  }

  if (legacyJobs.length === 0) {
    return null;
  }

  const stalenessPolicy = getJobStalenessPolicy();
  const legacySeenAtMs = latestMtimeMs > 0 ? latestMtimeMs : Date.now();
  const dedupedLegacyJobs = dedupeJobsByKey(legacyJobs)
    .filter((job) => !stalenessPolicy || !isStaleScrapedJob(job, legacySeenAtMs, stalenessPolicy));
  const repaired = repairGenericCachedJobTitles(componentName, dedupedLegacyJobs);
  console.log(
    `[LegacyCacheLoad] ${componentName}: legacyShardRows=${legacyJobs.length} deduped=${dedupedLegacyJobs.length} repaired=${repaired.jobs.length}`,
  );

  if (repaired.correctedCount > 0) {
    console.log(`[CacheRepair] ${componentName}: corrected ${repaired.correctedCount} generic cached job titles`);
  }

  return {
    jobs: repaired.jobs,
    updatedAtMs: latestMtimeMs > 0 ? latestMtimeMs : null,
  };
}

async function hydrateSqliteFromLegacyCache(componentName: string): Promise<{ jobs: ScrapedJob[]; updatedAtMs: number | null } | null> {
  if (isSqlOnlyCacheLoadingEnabled()) {
    return null;
  }

  const legacy = await readLegacyCache(componentName);
  if (!legacy) {
    return null;
  }

  const hydrateTimestamp = legacy.updatedAtMs ?? Date.now();
  try {
    recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'legacy-read-hit');
    await writeCacheWithTimestamp(componentName, legacy.jobs, hydrateTimestamp, { writeMode: 'hydrate', markFresh: true });
    console.log(`[ScrapedJobsDb] Hydrated ${legacy.jobs.length} legacy cached jobs for ${componentName} into SQLite`);
  } catch (error) {
    console.warn(`[ScrapedJobsDb] Failed to hydrate SQLite from legacy cache for ${componentName}: ${String(error)}`);
  }

  return legacy;
}

function getComponentUpdatedAtMs(componentName: string): number | null {
  const db = getCacheDb();
  const row = db.prepare(
    'SELECT updated_at_ms FROM component_cache_state WHERE component_name = ?',
  ).get(componentName) as { updated_at_ms?: number } | undefined;

  if (!row || !Number.isFinite(Number(row.updated_at_ms))) {
    recordDatabaseRead(SCRAPED_JOBS_DB_FILE, false);
    recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'db-read-miss');
    return null;
  }

  recordDatabaseRead(SCRAPED_JOBS_DB_FILE, true);
  recordHybridCacheFlow(SCRAPED_JOBS_DB_FILE, 'db-read-hit');

  return Number(row.updated_at_ms);
}

export function getFreshCacheAge(
  componentName: string,
  ttlMs = DEFAULT_CACHE_TTL_MS,
): { ageMs: number; refreshInMs: number; ttlMs: number } | null {
  const updatedAtMs = getComponentUpdatedAtMs(componentName);
  if (!updatedAtMs) {
    return null;
  }

  const ageMs = Math.max(0, Date.now() - updatedAtMs);
  return {
    ageMs,
    refreshInMs: Math.max(0, ttlMs - ageMs),
    ttlMs,
  };
}

/** Whether the component's stored jobs are within their refresh interval (without reading them). */
export function isComponentCacheFresh(componentName: string, ttlMs = DEFAULT_CACHE_TTL_MS): boolean {
  const updatedAtMs = getComponentUpdatedAtMs(componentName);
  return updatedAtMs !== null && Date.now() - updatedAtMs <= ttlMs;
}

/** Job keys stored for a component (for telling new jobs from known ones without loading them). */
/**
 * Every component with stored jobs, in name order. 2026-10-17 (the server optimizer): `SELECT DISTINCT` walked every entry
 * of the component index (millions of jobs: 0.24 s cached, ~6 s not, on the event loop at each page-signals pass); this
 * steps from one name to the next (one index seek each, ~70 names), the same names in the same order.
 */
export function selectStoredComponentNames(): string[] {
  return (getCacheDb().prepare(`WITH RECURSIVE names(name) AS (
      SELECT (SELECT min(component_name) FROM scraped_jobs)
      UNION ALL SELECT (SELECT min(component_name) FROM scraped_jobs WHERE component_name > names.name) FROM names WHERE names.name IS NOT NULL
    ) SELECT name AS component_name FROM names WHERE name IS NOT NULL`).all() as Array<{ component_name: string }>).map((row) => row.component_name);
}

export function readComponentJobKeys(componentName: string): string[] {
  const rows = getCacheDb().prepare('SELECT job_key FROM scraped_jobs WHERE component_name = ?').all(componentName) as Array<{ job_key: string }>;
  return rows.map((row) => row.job_key);
}

/**
 * Marks stored jobs as seen now without rewriting them: for sources that re-read a posting only when
 * it changes (its sitemap entry), so unchanged, still-listed postings don't go stale. Returns the
 * number of rows touched.
 */
export function touchScrapedJobKeys(componentName: string, jobKeys: readonly string[], seenAtMs = Date.now()): number {
  if (jobKeys.length === 0) return 0;
  const db = getCacheDb();
  recordDatabaseWrite(SCRAPED_JOBS_DB_FILE);
  const touch = db.prepare('UPDATE scraped_jobs SET last_seen_at_ms = ? WHERE component_name = ? AND job_key = ?');
  let touched = 0;
  db.exec('BEGIN IMMEDIATE;');
  try {
    for (const key of jobKeys) touched += Number(touch.run(seenAtMs, componentName, key).changes ?? 0);
    db.exec('COMMIT;');
  } catch (error) {
    db.exec('ROLLBACK;');
    throw error;
  }
  return touched;
}

/**
 * Keys of a component's stored jobs, optionally narrowed by an SQL condition over the row
 * (payload_json, last_seen_at_ms, ...). Conditions come from SourceCompliance's fixed rules only.
 */
/** A component's stored jobs: key, employer, address and when last seen (for finding copies of one posting). */
export function selectJobIdentities(componentName: string): Array<{ jobKey: string; company: string; sourceUrl: string; seenMs: number }> {
  const rows = getCacheDb()
    .prepare(`SELECT job_key, json_extract(payload_json, '$.company_name') AS company, json_extract(payload_json, '$.source_url') AS url,
                     COALESCE(last_seen_at_ms, updated_at_ms) AS seen FROM scraped_jobs WHERE component_name = ?`)
    .all(componentName) as Array<{ job_key: string; company: string | null; url: string | null; seen: number | null }>;
  return rows.map((row) => ({ jobKey: row.job_key, company: String(row.company ?? ''), sourceUrl: String(row.url ?? ''), seenMs: Number(row.seen ?? 0) }));
}

export function selectScrapedJobKeys(componentName: string, where?: string): string[] {
  const rows = getCacheDb()
    .prepare(`SELECT job_key FROM scraped_jobs WHERE component_name = ?${where ? ` AND (${where})` : ''}`)
    .all(componentName) as Array<{ job_key: string }>;
  return rows.map((row) => row.job_key);
}

/** Keys of a component's jobs last seen this long before its newest sighting (no longer listed). */
export function selectUnlistedJobKeys(componentName: string, unseenForMs: number): string[] {
  const newest = getCacheDb()
    .prepare('SELECT MAX(COALESCE(last_seen_at_ms, updated_at_ms)) AS newest FROM scraped_jobs WHERE component_name = ?')
    .get(componentName) as { newest?: number | null } | undefined;
  if (!newest?.newest) return [];
  return selectScrapedJobKeys(componentName, `COALESCE(last_seen_at_ms, updated_at_ms) < ${Number(newest.newest) - unseenForMs}`);
}

export interface StoredJobPage {
  rowid: number;
  jobKey: string;
  url: string;
  company: string;
  /** The stored description's length as stored (HTML included): a stub's is short (fillJobDescriptionFromPage). */
  descriptionChars: number;
}

function storedJobPage(row: { rowid: number; job_key: string; url: unknown; company: unknown; description_chars: unknown }): StoredJobPage {
  return { rowid: Number(row.rowid), jobKey: row.job_key, url: String(row.url ?? '').trim(), company: String(row.company ?? ''), descriptionChars: Number(row.description_chars ?? 0) };
}

// Descriptions from the job's own page (2026-10-06, the owner's "repair missing or truncated summaries"): many job lists
// give no description at all (Workday's gives its requisition ID, "JR-0109169"; JazzHR, ADP, Taleo, SuccessFactors and
// others an empty one), about 1.8 million stored jobs. The page checks (pageSignals/) read each job's page anyway, and
// where it offers the posting to search engines as JobPosting markup, its description fills the stub
// (description_source 'job page'): pay and tags are worked out again from it, and a later scrape whose list brings only
// the stub keeps it. The page's markup is also what lets the whole text be shown (DescriptionDisplay.ts).
export const STUB_DESCRIPTION_CHARS = 120;

function visibleText(value: unknown): string {
  return String(value ?? '').replace(/<[^>]*>/g, ' ').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, ' ').trim();
}

function titleWords(title: string): Set<string> {
  return new Set(title.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '').split(/[^\p{L}\p{N}]+/u).filter((word) => word.length > 1));
}

/** Whether two titles name one posting: most of the shorter one's words are in the other ("Senior RN - ICU" / "Senior RN, ICU (Nights)"). */
export function sameJobTitle(a: string, b: string): boolean {
  const left = titleWords(a);
  const right = titleWords(b);
  if (left.size === 0 || right.size === 0) return false;
  const shared = [...left].filter((word) => right.has(word)).length;
  return shared / Math.min(left.size, right.size) >= 0.6;
}

/** Whether a description is missing or only a stub (an ID, a one-line teaser). */
export function isStubDescription(value: unknown): boolean {
  return visibleText(value).length < STUB_DESCRIPTION_CHARS;
}

/** A stub, or a teaser the list cut off ("...", "…"): iCIMS's and Phenom's lists give the opening lines only. */
export function isPartialDescription(value: unknown): boolean {
  const text = visibleText(value);
  return text.length < STUB_DESCRIPTION_CHARS || (text.length < 1_000 && /(?:\.\.\.|…)$/.test(text));
}

/** A job whose list gave only a stub or a teaser keeps the description its page gave before. */
export function withPageDescription(componentName: string, job: ScrapedJob, stored: (componentName: string, jobKey: string) => string | undefined): ScrapedJob {
  if (!isPartialDescription(job.description)) return job;
  const description = stored(componentName, buildScrapedJobKey(job));
  return description && !isStubDescription(description) ? { ...job, description, description_source: 'job page' } : job;
}

/** The job with its page's description, or null: its own is whole, the page's is no longer, or the page's posting is another job. */
export function jobFilledFromPage(job: ScrapedJob, description: string, title: string): ScrapedJob | null {
  if (isPartialDescription(description) || !isPartialDescription(job.description)) return null;
  if (visibleText(description).length <= visibleText(job.description).length) return null;
  // The page's posting must be this job: a page that now shows another posting (or a list) leaves it alone.
  if (!sameJobTitle(String(job.name ?? ''), title)) return null;
  return withoutContactDetails(reenrichScrapedJob({ ...job, description, description_source: 'job page' }));
}

/**
 * Fills a stored job's stub description with the one its page gave (pageSignals/): pay and tags worked out again, contact
 * details taken out. Returns the job as stored and its last-seen time (for the search index), or null when the stored
 * description isn't a stub or the page's is no longer.
 */
export function fillJobDescriptionFromPage(componentName: string, jobKey: string, description: string, title: string): { job: ScrapedJob; seenMs: number } | null {
  if (isStubDescription(description)) return null;
  const db = getCacheDb();
  const row = db.prepare('SELECT payload_json, last_seen_at_ms, updated_at_ms FROM scraped_jobs WHERE component_name = ? AND job_key = ?')
    .get(componentName, jobKey) as { payload_json: string; last_seen_at_ms: number | null; updated_at_ms: number } | undefined;
  if (!row) return null;
  const filled = jobFilledFromPage(JSON.parse(row.payload_json) as ScrapedJob, description, title);
  if (!filled) return null;
  db.prepare('UPDATE scraped_jobs SET payload_json = ? WHERE component_name = ? AND job_key = ?').run(JSON.stringify(filled), componentName, jobKey);
  return { job: filled, seenMs: Number(row.last_seen_at_ms ?? row.updated_at_ms) };
}

/** The next stored jobs of a component after a rowid, with their page URL and company (for pageSignals/). */
export function selectJobPagesAfter(componentName: string, afterRowid: number, limit: number): StoredJobPage[] {
  const rows = getCacheDb().prepare(`
    SELECT rowid, job_key, json_extract(payload_json, '$.source_url') AS url, json_extract(payload_json, '$.company_name') AS company,
      length(json_extract(payload_json, '$.description')) AS description_chars
    FROM scraped_jobs WHERE component_name = ? AND rowid > ? ORDER BY rowid LIMIT ?
  `).all(componentName, afterRowid, limit) as Array<{ rowid: number; job_key: string; url: unknown; company: unknown; description_chars: unknown }>;
  return rows.map(storedJobPage);
}

/** A component's stored jobs whose page is on one of these hosts. */
export function selectJobPagesOnHosts(componentName: string, hosts: readonly string[]): StoredJobPage[] {
  if (hosts.length === 0) return [];
  const patterns = hosts.flatMap((host) => [`http://${host}/%`, `https://${host}/%`, `http://${host}`, `https://${host}`]);
  const rows = getCacheDb().prepare(`
    SELECT rowid, job_key, url, company, description_chars FROM (
      SELECT rowid, job_key, json_extract(payload_json, '$.source_url') AS url, json_extract(payload_json, '$.company_name') AS company,
        length(json_extract(payload_json, '$.description')) AS description_chars
      FROM scraped_jobs WHERE component_name = ?
    ) WHERE ${patterns.map(() => 'url LIKE ?').join(' OR ')}
  `).all(componentName, ...patterns) as Array<{ rowid: number; job_key: string; url: unknown; company: unknown; description_chars: unknown }>;
  return rows.map(storedJobPage);
}

/** Deletes stored jobs by key; returns how many rows went. */
export function deleteScrapedJobRows(componentName: string, jobKeys: readonly string[]): number {
  if (jobKeys.length === 0) return 0;
  const db = getCacheDb();
  recordDatabaseWrite(SCRAPED_JOBS_DB_FILE);
  const remove = db.prepare('DELETE FROM scraped_jobs WHERE component_name = ? AND job_key = ?');
  let removed = 0;
  db.exec('BEGIN IMMEDIATE;');
  try {
    for (const key of jobKeys) removed += Number(remove.run(componentName, key).changes ?? 0);
    db.exec('COMMIT;');
  } catch (error) {
    db.exec('ROLLBACK;');
    throw error;
  }
  return removed;
}

/** Forgets when a component was last refreshed (for sources that no longer run). */
export function deleteComponentCacheState(componentName: string): void {
  getCacheDb().prepare('DELETE FROM component_cache_state WHERE component_name = ?').run(componentName);
}

/** Deletes a component's pre-database JSON cache files (cache/<Component>.json and its shards). */
export async function deleteLegacyCacheFiles(componentName: string): Promise<string[]> {
  let fileNames: string[] = [];
  try {
    fileNames = await fs.readdir(CACHE_DIR);
  } catch {
    return [];
  }
  const pattern = buildLegacyCachePattern(componentName);
  const removed = fileNames.filter((name) => pattern.test(name));
  for (const name of removed) await fs.rm(path.join(CACHE_DIR, name), { force: true });
  return removed;
}

export async function ensureCacheDir(): Promise<void> {
  await fs.mkdir(CACHE_DIR, { recursive: true });
  getCacheDb();

  if (!hasLoggedCacheAggregateSummary) {
    hasLoggedCacheAggregateSummary = true;
    logScrapedJobCacheAggregateSummary('startup');
  }
}

export async function readFreshCache(componentName: string, ttlMs = DEFAULT_CACHE_TTL_MS): Promise<ScrapedJob[] | null> {
  await ensureCacheDir();

  const sqliteUpdatedAtMs = getComponentUpdatedAtMs(componentName);
  if (sqliteUpdatedAtMs) {
    const sqliteCacheAgeMs = Date.now() - sqliteUpdatedAtMs;
    if (sqliteCacheAgeMs <= ttlMs) {
      const sqliteJobs = readComponentJobsFromSqlite(componentName);
      if (sqliteJobs) {
        return sqliteJobs;
      }
    }
  }

  const legacy = await hydrateSqliteFromLegacyCache(componentName);
  if (!legacy) {
    return null;
  }

  const legacyUpdatedAtMs = legacy.updatedAtMs ?? 0;
  const legacyCacheAgeMs = Date.now() - legacyUpdatedAtMs;
  if (legacyUpdatedAtMs > 0 && legacyCacheAgeMs > ttlMs) {
    return null;
  }

  return legacy.jobs;
}

export async function readAnyCache(componentName: string): Promise<ScrapedJob[] | null> {
  await ensureCacheDir();

  const sqliteCached = readComponentJobsFromSqlite(componentName);
  if (sqliteCached) {
    return sqliteCached;
  }

  const legacy = await hydrateSqliteFromLegacyCache(componentName);
  return legacy?.jobs ?? null;
}

/** Inserts rows for jobs not yet stored. Doesn't mark the component fresh or refresh existing rows. */
export async function writeCache(componentName: string, jobs: ScrapedJob[]): Promise<void> {
  await ensureCacheDir();
  await writeCacheWithTimestamp(componentName, jobs, Date.now());
}

/** Stored jobs of a component by key, with when each was last seen. */
export function readStoredJobs(componentName: string, jobKeys: readonly string[]): Array<{ jobKey: string; job: ScrapedJob; lastSeenMs: number }> {
  const read = getCacheDb().prepare('SELECT payload_json, last_seen_at_ms FROM scraped_jobs WHERE component_name = ? AND job_key = ?');
  const out: Array<{ jobKey: string; job: ScrapedJob; lastSeenMs: number }> = [];
  for (const jobKey of jobKeys) {
    const row = read.get(componentName, jobKey) as { payload_json?: string; last_seen_at_ms?: number } | undefined;
    if (row?.payload_json) out.push({ jobKey, job: JSON.parse(row.payload_json) as ScrapedJob, lastSeenMs: Number(row.last_seen_at_ms ?? 0) });
  }
  return out;
}

/**
 * Saves changed payloads for jobs already stored (e.g. a renamed employer), keeping when each was last seen, and
 * refreshes them in the search index. A job's key mustn't change (it's matched by it). Returns how many rows changed.
 */
export async function rewriteStoredJobPayloads(componentName: string, jobs: ReadonlyArray<{ job: ScrapedJob; lastSeenMs: number }>): Promise<number> {
  const update = getCacheDb().prepare('UPDATE scraped_jobs SET payload_json = ? WHERE component_name = ? AND job_key = ?');
  let changed = 0;
  for (const { job } of jobs) changed += Number(update.run(JSON.stringify(job), componentName, buildScrapedJobKey(job)).changes ?? 0);
  const bySeen = new Map<number, ScrapedJob[]>();
  for (const { job, lastSeenMs } of jobs) bySeen.set(lastSeenMs, [...(bySeen.get(lastSeenMs) ?? []), job]);
  for (const [seenMs, seenJobs] of bySeen) await indexSavedJobsIfBuilt(componentName, seenJobs, seenMs);
  return changed;
}

/**
 * Persists jobs a live scrape just returned: inserts new ones and refreshes
 * last_seen_at_ms + payload for known ones. Pass markFresh only when the scrape
 * covered everything it planned to, so partial runs resume next time.
 */
/**
 * Marks a component fresh (a complete run) without saving any job: a streaming run saved its jobs as it handed them back
 * (ScrapeRunContext streamedJobs), so its last save never marked it. writeSaveChunk marks it on the last chunk otherwise.
 */
export function markComponentFresh(componentName: string, updatedAtMs = Date.now()): void {
  if (getBlockedSource(componentName)) return;
  getCacheDb().prepare(`
    INSERT INTO component_cache_state(component_name, updated_at_ms)
    VALUES (?, ?)
    ON CONFLICT(component_name)
    DO UPDATE SET updated_at_ms = excluded.updated_at_ms
  `).run(componentName, updatedAtMs);
}

export async function writeScrapedJobs(
  componentName: string,
  jobs: ScrapedJob[],
  options: { markFresh: boolean },
): Promise<void> {
  await ensureCacheDir();
  await writeCacheWithTimestamp(componentName, jobs, Date.now(), { seenInScrape: true, markFresh: options.markFresh });
}

export async function hydrateAllLegacyScrapedJobsToDatabase(): Promise<{ componentsHydrated: number; rowsHydrated: number }> {
  await ensureCacheDir();

  let fileNames: string[] = [];
  try {
    fileNames = await fs.readdir(CACHE_DIR);
  } catch {
    return { componentsHydrated: 0, rowsHydrated: 0 };
  }

  const skipFiles = new Set([
    'scrapedemployers.json',
    'locationsearch.json',
    'locations.json',
    'llmanswers.json',
    'cachesNeedUpdating.json',
  ]);

  const componentNames = new Set<string>();
  for (const fileName of fileNames) {
    if (!fileName.toLowerCase().endsWith('.json')) {
      continue;
    }
    if (skipFiles.has(fileName)) {
      continue;
    }
    const withoutExt = fileName.slice(0, -5);
    const match = withoutExt.match(/^(.*?)(?:_\d+)?$/);
    const componentName = String(match?.[1] ?? '').trim();
    if (componentName) {
      componentNames.add(componentName);
    }
  }

  let componentsHydrated = 0;
  let rowsHydrated = 0;
  for (const componentName of componentNames) {
    const legacy = await readLegacyCache(componentName);
    if (!legacy || legacy.jobs.length === 0) {
      continue;
    }
    const hydrateTimestamp = legacy.updatedAtMs ?? Date.now();
    await writeCacheWithTimestamp(componentName, legacy.jobs, hydrateTimestamp, { writeMode: 'hydrate', markFresh: true });
    componentsHydrated += 1;
    rowsHydrated += legacy.jobs.length;
  }

  return { componentsHydrated, rowsHydrated };
}
