// Recounts the tag cloud from the jobs DB into the search index, without rebuilding the index:
// npm run search-index:tag-cloud
// Reads scraped_jobs read-only and writes one meta row; a running server picks the new cloud up at its
// next maintenance pass (or restart).
import 'dotenv/config';
import { DatabaseSync } from 'node:sqlite';
import { CACHE_DB_FILE } from '../database/CacheDatabase.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { TagCloudCounter } from '../server/TagCloud.js';
import { prepareIndexedJob } from './jobDocument.js';
import { SEARCH_INDEX_FILE } from './searchIndexPaths.js';
import { SearchIndexStore } from './SearchIndexStore.js';

const CHUNK = 5_000;
const STORED_TAG_CLOUD_WORDS = 5_000;
const started = Date.now();
const source = new DatabaseSync(process.env.SEARCH_INDEX_SOURCE_DB || CACHE_DB_FILE, { readOnly: true });
const readChunk = source.prepare('SELECT rowid AS r, component_name AS c, payload_json AS p FROM scraped_jobs WHERE rowid > ? ORDER BY rowid LIMIT ?');
const counter = new TagCloudCounter(3_000_000);
let lastRowid = 0;
let read = 0;
for (;;) {
  const rows = readChunk.all(lastRowid, CHUNK) as Array<{ r: number; c: string; p: string }>;
  if (rows.length === 0) break;
  lastRowid = rows[rows.length - 1].r;
  for (const row of rows) {
    try {
      counter.add(prepareIndexedJob(row.c, JSON.parse(row.p) as ScrapedJob));
    } catch {
      // Skip malformed rows.
    }
  }
  read += rows.length;
  if (read % 500_000 < CHUNK) console.log(`[TagCloud] read=${read} ${Math.round((Date.now() - started) / 1000)}s`);
}
source.close();

const store = new SearchIndexStore(SEARCH_INDEX_FILE);
store.setMeta('tag_cloud', JSON.stringify(counter.topUnfiltered(STORED_TAG_CLOUD_WORDS)));
store.close();
console.log(`[TagCloud] Done: ${read} jobs in ${Math.round((Date.now() - started) / 1000)}s; top words: ${counter.top(15).map((entry) => entry.word).join(', ')}`);
