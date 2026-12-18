import { existsSync, statSync } from 'node:fs';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { buildScrapedJobKey } from '../scraping/core/JobKey.js';
import { canonicalEmployerName } from '../scraping/core/EmployerNameAlias.js';
import scrapedEmployerCache, { onEmployerSaved } from '../scraping/core/ScrapedEmployerCache.js';
import { setIndexedResumeScorer } from '../searching/SearchResumeMatch.js';
import { getCacheDb } from '../database/connection.js';
import { scoreIndexedResume } from './indexedResumeScore.js';
import { buildIndexedJobDocument, employerAiScore, jobContentHash, prepareIndexedJob, scoreLevel } from './jobDocument.js';
import { SearchIndexQuery } from './SearchIndexQuery.js';
import { isFtsSegmentLimitError, SearchIndexStore } from './SearchIndexStore.js';
import { SEARCH_INDEX_FILE } from './searchIndexPaths.js';

export { SEARCH_INDEX_FILE };

// The server's handle on the search index (cache/search_index.sqlite). Nothing happens until the
// index has been built once (npm run search-index:build); after that it is kept current as jobs are
// saved and employers get their AI scores. Stale postings stay (they still show up in search, ranked
// by the usual freshness score). Searches use it with SEARCH_BACKEND=index.

// Jobs indexed per synchronous stretch: 2,000 blocked the event loop ~1 s at a time while a big component was re-saved, and
// searches waited behind it (2026-10-06); 500 keeps each stretch short.
const INDEX_CHUNK = 500;
// Between chunks of a large save the writer merges for a moment, so a burst of commits can't pile up
// FTS segments faster than the background merge folds them together.
const MERGE_BETWEEN_CHUNKS_MS = 40;
// A chunk that hit FTS5's segment limit waits for a full catch-up merge, then retries once.
const SEGMENT_LIMIT_MERGE_MS = 30_000;
const MERGE_SLICE_MS = 25;

interface SearchIndexHandle {
  store: SearchIndexStore;
  query: SearchIndexQuery;
}

let handle: SearchIndexHandle | null | undefined;
let openedInode = 0;
let lastInodeCheckMs = 0;
let employerListenerAdded = false;
let lastWriteMs = 0;
let merging = false;

function currentInode(): number {
  try {
    return statSync(SEARCH_INDEX_FILE).ino;
  } catch {
    return 0;
  }
}

/** SEARCH_BACKEND=index: search, company pages and background work run off the index, with no job pool. */
export function isIndexBackendRequested(): boolean {
  return String(process.env.SEARCH_BACKEND ?? '').trim().toLowerCase() === 'index';
}

/** The open index, or null when it hasn't been built (or can't be opened). */
export function getSearchIndex(): SearchIndexHandle | null {
  // A rebuild writes a new file and renames it into place; notice that and reopen.
  const now = Date.now();
  if (handle !== undefined && now - lastInodeCheckMs > 60_000) {
    lastInodeCheckMs = now;
    if (currentInode() !== openedInode) resetSearchIndexHandle();
  }
  if (handle !== undefined) return handle;
  handle = null;
  lastInodeCheckMs = now;
  openedInode = currentInode();
  if (!existsSync(SEARCH_INDEX_FILE)) return handle;
  try {
    const store = new SearchIndexStore(SEARCH_INDEX_FILE);
    if (!store.getMeta('built_at')) {
      store.close();
      console.log(`[SearchIndex] ${SEARCH_INDEX_FILE} exists but was never fully built; run npm run search-index:build.`);
      return handle;
    }
    const opened: SearchIndexHandle = { store, query: new SearchIndexQuery(store) };
    handle = opened;
    store.onFtsWrite = () => {
      lastWriteMs = Date.now();
      scheduleFtsMerge();
    };
    // Finish any merging left from before a restart.
    scheduleFtsMerge();
    setIndexedResumeScorer((job, resumeText) => scoreIndexedResume(opened.store, job, resumeText));
    if (!employerListenerAdded) {
      employerListenerAdded = true;
      onEmployerSaved(reindexEmployerScores);
    }
    console.log(`[SearchIndex] Opened ${SEARCH_INDEX_FILE} (built ${store.getMeta('built_at')}).`);
  } catch (error) {
    console.warn('[SearchIndex] Could not open the search index:', error);
  }
  return handle;
}

/** When a job was last written to the index (0 = not since startup): search caches key off it. */
export function getLastIndexWriteMs(): number {
  return lastWriteMs;
}

/**
 * Merges the FTS index's b-trees in short slices, yielding between them, until none need merging.
 * Writes start it (SearchIndexStore turns off FTS5's own merging, which blocks for up to a minute).
 */
function scheduleFtsMerge(): void {
  if (merging) return;
  merging = true;
  const slice = () => {
    const store = handle?.store;
    let more = false;
    try {
      const started = Date.now();
      do {
        more = store?.mergeStep() ?? false;
      } while (more && Date.now() - started < MERGE_SLICE_MS);
    } catch (error) {
      console.warn('[SearchIndex] FTS merge step failed:', error);
      more = false;
    }
    if (more) {
      setImmediate(slice);
    } else {
      merging = false;
    }
  };
  setImmediate(slice);
}

function employerFor(job: ScrapedJob): ScrapedEmployer | null {
  const name = String(job.company_name ?? '').trim();
  return name ? scrapedEmployerCache.getEmployerScoresByName(name) : null;
}

/**
 * Adds or refreshes jobs just written to the jobs DB. Jobs already indexed with the same content and
 * score only get their last-seen time updated; the rest are (re)tokenized. Yields between chunks.
 */
export async function indexSavedJobs(componentName: string, jobs: readonly ScrapedJob[], seenMs: number): Promise<void> {
  const index = getSearchIndex();
  if (!index || jobs.length === 0) return;
  const started = Date.now();
  let changed = 0;
  let failed = 0;
  let firstError: unknown = null;
  const indexChunk = (chunkJobs: readonly ScrapedJob[]) => {
    const chunk = chunkJobs.map((job) => {
      const employer = employerFor(job);
      return { job, employer, jobKey: buildScrapedJobKey(job), contentHash: jobContentHash(job), level: scoreLevel(employerAiScore(employer)), seenMs };
    });
    const needsUpsert = index.store.touchUnchanged(componentName, chunk);
    const entries = chunk.filter((entry) => needsUpsert.has(entry.jobKey)).map((entry) => ({
      doc: buildIndexedJobDocument(componentName, prepareIndexedJob(componentName, entry.job), entry.jobKey, entry.employer, entry.contentHash),
      seenMs,
    }));
    const result = index.store.upsert(componentName, entries);
    changed += result.inserted + result.updated + result.moved;
  };
  for (let start = 0; start < jobs.length; start += INDEX_CHUNK) {
    const chunkJobs = jobs.slice(start, start + INDEX_CHUNK);
    try {
      try {
        indexChunk(chunkJobs);
      } catch (error) {
        if (!isFtsSegmentLimitError(error)) throw error;
        console.warn(`[SearchIndex] FTS segment limit reached while indexing ${componentName}; merging, then retrying.`);
        index.store.mergeUntilDone(SEGMENT_LIMIT_MERGE_MS);
        indexChunk(chunkJobs);
      }
    } catch (error) {
      // 2026-11-05 (server health): a chunk that lost the write lock to the apply layer's bulk moves ("database is locked") is tried again a
      // few times a little later, without blocking the event loop (the busy timeout does); only then is it left for its next scrape.
      let recovered = false
      if (/database is locked|SQLITE_BUSY/i.test(String((error as Error)?.message ?? error))) {
        for (const waitMs of [2_000, 6_000, 15_000]) {
          await new Promise<void>((resolve) => setTimeout(resolve, waitMs))
          try { indexChunk(chunkJobs); recovered = true; break } catch { /* try again */ }
        }
      }
      if (!recovered) {
        // One bad chunk doesn't stop the rest; its jobs are indexed on their next scrape.
        failed += chunkJobs.length;
        firstError ??= error;
      }
    }
    if (start + INDEX_CHUNK < jobs.length) {
      index.store.mergeUntilDone(MERGE_BETWEEN_CHUNKS_MS);
      await new Promise<void>((resolve) => setImmediate(resolve));
    }
  }
  if (failed > 0) console.warn(`[SearchIndex] Failed to index ${failed} of ${jobs.length} ${componentName} job(s):`, firstError);
  if (jobs.length >= 1_000) console.log(`[SearchIndex] Indexed ${changed} ${componentName} job(s) in ${Date.now() - started}ms.`);
}

/** An employer's AI scores arrived: move its jobs to their new place in score order. */
export function reindexEmployerScores(employer: ScrapedEmployer): void {
  const index = getSearchIndex();
  const name = String(employer.name ?? '').trim();
  if (!index || !name) return;
  try {
    const moved = index.store.rescoreEmployer(name.toLowerCase(), canonicalEmployerName(name),
      (employerKey) => scoreLevel(employerAiScore(scrapedEmployerCache.getEmployerScoresByName(employerKey))));
    if (moved > 0) {
      console.log(`[SearchIndex] Moved ${moved} job(s) of ${name} to their scored position.`);
    }
  } catch (error) {
    console.warn(`[SearchIndex] Failed to rescore ${name}:`, error);
  }
}

/**
 * 2026-10-26 (the owner: every surface shows the same scores): a one-off move of every AI-scored employer's jobs to their
 * user-facing score position, for the scoring-versions CLI (`npm run scoring-versions -- reposition`), which runs while no
 * server is up. Each employer is moved as reindexEmployerScores moves it; jobs already at their position don't move.
 */
export function repositionScoredEmployers(): { employers: number; moved: number; failed: number } {
  const index = getSearchIndex();
  if (!index) throw new Error('The search index is not open.');
  const rows = getCacheDb().prepare(`SELECT DISTINCT name FROM scraped_employer_cache WHERE TRIM(name) != '' AND (scorecard_json != ''
      OR ai_score > 0 OR ai_red_flag_score > 0 OR ai_impact_score > 0 OR employee_qol_score > 0)`).all() as Array<{ name: string }>;
  let moved = 0;
  let employers = 0;
  let failed = 0;
  for (const row of rows) {
    const name = String(row.name ?? '').trim();
    if (!name) continue;
    employers += 1;
    // A write that fails is rolled back, and the store reloads its row counters then: a retry allocates from them again
    // (another writer, such as the scoring-versions apply runner, can take the row numbers this one counted on).
    for (let attempt = 1; ; attempt += 1) {
      try {
        moved += index.store.rescoreEmployer(name.toLowerCase(), canonicalEmployerName(name),
          (employerKey) => scoreLevel(employerAiScore(scrapedEmployerCache.getEmployerScoresByName(employerKey))));
        break;
      } catch (error) {
        if (attempt >= 5) {
          failed += 1;
          console.warn(`[SearchIndex] Reposition of ${name} failed after ${attempt} tries:`, error);
          break;
        }
      }
    }
  }
  return { employers, moved, failed };
}

/** Test hook: forget the open handle (the next call reopens). */
export function resetSearchIndexHandle(): void {
  handle?.store.close();
  handle = undefined;
  setIndexedResumeScorer(null);
}
