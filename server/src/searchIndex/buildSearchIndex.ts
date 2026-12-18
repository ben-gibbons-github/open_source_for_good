// Full (re)build of the search index from the jobs DB: npm run search-index:build
// Reads scraped_jobs read-only (every job, stale ones included: they stay searchable), writes a fresh
// index next to the live one and swaps it in; a running server notices the new file within a minute
// and reopens it.
import 'dotenv/config';
import { renameSync, rmSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { CACHE_DB_FILE } from '../database/CacheDatabase.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import scrapedEmployerCache from '../scraping/core/ScrapedEmployerCache.js';
import { TagCloudCounter } from '../server/TagCloud.js';
import { getScraperComponentNames } from '../scraping/core/main/ScrapeJobMain.js';
import { DerivedDataCollector } from './indexCollectors.js';
import { componentRanking, markDuplicates, scanIndex } from './maintenance.js';
import { BUCKET_RULES_META, buildIndexedJobDocument, jobContentHash, prepareIndexedJob } from './jobDocument.js';
import { LOCATION_SCORING_VERSION } from '../searching/searchDistance/constants.js';
import { SEARCH_INDEX_FILE } from './searchIndexRuntime.js';
import { SearchIndexStore } from './SearchIndexStore.js';
import { getBlockedSource } from '../scraping/core/SourceCompliance.js';

const CHUNK = 5_000;
// Stored unfiltered and generously, so the server's stop word list can change without a rebuild.
const STORED_TAG_CLOUD_WORDS = 5_000;
const sourceFile = process.env.SEARCH_INDEX_SOURCE_DB || CACHE_DB_FILE;
const buildingFile = `${SEARCH_INDEX_FILE}.building`;
const started = Date.now();

for (const suffix of ['', '-wal', '-shm']) rmSync(`${buildingFile}${suffix}`, { force: true });
const source = new DatabaseSync(sourceFile, { readOnly: true });
const store = new SearchIndexStore(buildingFile, { bulk: true });
store.setMeta('build_started_at', new Date(started).toISOString());
const readChunk = source.prepare(`SELECT rowid AS r, component_name AS c, job_key AS k, payload_json AS p,
  COALESCE(last_seen_at_ms, updated_at_ms) AS seen FROM scraped_jobs WHERE rowid > ? ORDER BY rowid LIMIT ?`);
const tagCloud = new TagCloudCounter(3_000_000);
console.log(`[SearchIndexBuild] Reading ${sourceFile} (${scrapedEmployerCache.aiEmployerCount} employers with AI data) into ${buildingFile}`);

let lastRowid = 0;
let read = 0;
let indexed = 0;
let lastLog = Date.now();
/** Indexes rows after lastRowid until there are none left. */
function readRemainingRows(): void {
  for (;;) {
    const rows = readChunk.all(lastRowid, CHUNK) as Array<{ r: number; c: string; k: string; p: string; seen: number }>;
    if (rows.length === 0) break;
    lastRowid = rows[rows.length - 1].r;
    const byComponent = new Map<string, Array<{ seenMs: number; doc: ReturnType<typeof buildIndexedJobDocument> }>>();
    for (const row of rows) {
      read += 1;
      // Blocked sources' jobs are purged at startup anyway (SourceCompliance.ts); don't index them.
      if (getBlockedSource(row.c)) continue;
      let raw: ScrapedJob;
      try {
        raw = JSON.parse(row.p) as ScrapedJob;
      } catch {
        continue;
      }
      const job = prepareIndexedJob(row.c, raw);
      tagCloud.add(job);
      const company = String(job.company_name ?? '').trim();
      const employer = company ? scrapedEmployerCache.getEmployerScoresByName(company) : null;
      const entries = byComponent.get(row.c) ?? [];
      // Each job keeps its own last-seen time.
      entries.push({ seenMs: Number(row.seen), doc: buildIndexedJobDocument(row.c, job, row.k, employer, jobContentHash(raw)) });
      byComponent.set(row.c, entries);
    }
    for (const [componentName, entries] of byComponent) indexed += store.upsert(componentName, entries).inserted;
    if (Date.now() - lastLog > 30_000) {
      lastLog = Date.now();
      console.log(`[SearchIndexBuild] read=${read} indexed=${indexed} ${Math.round((Date.now() - started) / 1000)}s`);
    }
  }
}

readRemainingRows();
store.optimize();
// Jobs the scrapers added while the index was being optimized.
readRemainingRows();
source.close();
store.setMeta('tag_cloud', JSON.stringify(tagCloud.topUnfiltered(STORED_TAG_CLOUD_WORDS)));
const duplicates = await markDuplicates(store, componentRanking(getScraperComponentNames()));
console.log(`[SearchIndexBuild] Duplicates: ${duplicates.urlDuplicates} same-URL copies, ${duplicates.relistings} cross-source re-listings (${duplicates.ms}ms)`);
const derivedCollector = new DerivedDataCollector();
const scan = await scanIndex(store, [derivedCollector], { yieldBetweenChunks: false });
const derived = await derivedCollector.builder.write(store, { yieldBetweenChunks: false });
console.log(`[SearchIndexBuild] Derived data: ${derived.employers} companies, ${derived.suggestions} suggestions, ${derived.spellingWords} spelling words (${scan.ms}ms)`);
// SEARCH_INDEX_VACUUM=false skips the VACUUM: it writes a full temporary copy of the index (~15 GB), more than the disk had
// free on 2026-10-17; a fresh build has little free space to reclaim.
if (process.env.SEARCH_INDEX_VACUUM?.trim().toLowerCase() !== 'false') store.compact();
store.setMeta(BUCKET_RULES_META, LOCATION_SCORING_VERSION);
store.setMeta('built_at', new Date().toISOString());
store.setMeta('jobs', String(indexed));
store.close();
for (const suffix of ['-wal', '-shm']) rmSync(`${SEARCH_INDEX_FILE}${suffix}`, { force: true });
renameSync(buildingFile, SEARCH_INDEX_FILE);
console.log(`[SearchIndexBuild] Done: ${indexed} jobs indexed (${read} read) in ${Math.round((Date.now() - started) / 1000)}s -> ${SEARCH_INDEX_FILE}`);
