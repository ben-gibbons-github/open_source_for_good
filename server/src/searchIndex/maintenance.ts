import { getSourceTier } from '../scraping/core/CrossSourceDedupe.js';
import { getJobStalenessPolicy, getUnseenStaleAfterMs, type JobStalenessPolicy } from '../scraping/core/JobStaleness.js';
import { DUPLICATE_STATE_META, ridBucketId, type BucketedJobRow, type SearchIndexStore } from './SearchIndexStore.js';

// Index-wide passes that replace what the server used to do over its in-memory job pool:
//   - rebucketJobs: after the location rules change, moves jobs to the bucket (country) they now get
//   - markDuplicates: flags rows the pool would have dropped (the same URL in two components; the
//     same role re-listed by a less authoritative source), so search, counts and queues skip them
//   - scanIndex: one chunked walk over every kept row, feeding collectors (company summaries and
//     suggestions, corpus counts, AI and classification queues, geocoding, debug coverage).
// Both read in chunks and yield between them, so a server keeps answering requests meanwhile.

// 2026-10-17 (the server optimizer): a start-up profile had 20,000-row duplicate chunks and 1,000-row scan chunks holding
// the event loop 0.5-2.7 s each, read cold from the 14.8 GB index (23 s and 11.5 s of blocks in all); a quarter of each
// keeps every step short. The walks, their order and the rows changed are the same at any chunk size.
const DUPLICATE_SCAN_CHUNK = 5_000;
const SCAN_CHUNK = 250;
const REBUCKET_SCAN_CHUNK = 5_000;
const REBUCKET_MOVE_CHUNK = 250;

function yieldToEventLoop(): Promise<void> {
  return new Promise<void>((resolve) => setImmediate(resolve));
}

/** Waits `ms` (timers run after pending requests): the background scan's rest between chunks, so searches are served meanwhile. */
function rest(ms: number): Promise<void> {
  return new Promise<void>((resolve) => setTimeout(resolve, ms));
}

/** Scraper components in declaration order: ties between sources go to the earlier one, as in the pool. */
export interface ComponentRanking {
  declarationRank(componentName: string): number;
  relistingRank(componentName: string): number;
}

export function componentRanking(componentNames: readonly string[]): ComponentRanking {
  const order = new Map(componentNames.map((name, index) => [name, index]));
  const declarationRank = (name: string) => order.get(name) ?? order.size;
  return {
    declarationRank,
    relistingRank: (name) => getSourceTier(name) * 100_000 + declarationRank(name),
  };
}

export interface DuplicateSummary {
  urlDuplicates: number;
  relistings: number;
  changed: number;
  ms: number;
  /** A walk of the whole index, or only the groups rows changed since the last pass touched. */
  mode: 'full' | 'incremental';
  /** Why a full pass ran (unset for an incremental one). */
  fullBecause?: string;
}

// Incremental marking (2026-10-17, the server optimizer; the owner approved it: "5: yes"). The full pass walks both
// indexes of the whole table (~8.5M rows, 14.8 GB file) at every start, scrape pass and geocoding run. A row's flag
// depends only on its URL group (rows with its job key) and its fingerprint group (rows with its dup_fp, and each of
// their URL groups), so after the triggers in SearchIndexStore.trackDuplicateChanges note what changed, re-marking the
// URL groups of the keys noted and the fingerprint groups of the fingerprints noted (and of every row in those URL
// groups) gives every row the flag a full pass would, and leaves the rest as the last pass did.
// A full pass still runs: with SEARCH_INDEX_FULL_DUPLICATES=true; when the component ranking changed (the scraper list or
// source tiers); when nothing is known of a last pass (a new or rebuilt file, or one a build wrote); every
// SEARCH_INDEX_FULL_DUPLICATES_HOURS (default 24, 0 = never on age alone); and when more than DUPLICATE_INCREMENTAL_MAX keys
// changed (re-reading that many groups one by one costs more than the walk).
// Rows written while a pass runs are noted after the change it started from; they stay noted for the next pass, which
// re-marks their groups (a full pass has always worked on what it read, and left the rest to the next one).
// Measured on a copy of the live index's 8.5M rows (2026-10-18, warm): ~40 µs a changed key incremental, ~4.7 s a full
// walk; 40k keys took 2.2 s, 200k 7.8 s. Above this many keys the walk is cheaper.
const DUPLICATE_INCREMENTAL_MAX = 60_000;
const DUPLICATE_GROUP_CHUNK = 500;

interface DuplicateState {
  /** The ranking the flags were set under: each component's id, name and both ranks. */
  ranking: string;
  /** When the last full pass ended. */
  fullAtMs: number;
  /** Same-URL copies as of the last change the last pass covered (for the summary of the next incremental one). */
  urlDuplicates: number;
}

function rankingSignature(store: SearchIndexStore, ranking: ComponentRanking): string {
  const components = store.db.prepare('SELECT id, name FROM components ORDER BY id').all() as Array<{ id: number; name: string }>;
  return JSON.stringify(components.map(({ id, name }) => [id, name, ranking.declarationRank(name), ranking.relistingRank(name)]));
}

function readDuplicateState(store: SearchIndexStore): DuplicateState | null {
  try {
    const parsed = JSON.parse(String(store.getMeta(DUPLICATE_STATE_META) ?? '')) as DuplicateState;
    return typeof parsed?.ranking === 'string' && Number.isFinite(parsed.fullAtMs) && Number.isFinite(parsed.urlDuplicates) ? parsed : null;
  } catch {
    return null;
  }
}

function fullPassHours(env: NodeJS.ProcessEnv = process.env): number {
  const hours = Number(env.SEARCH_INDEX_FULL_DUPLICATES_HOURS ?? 24);
  return Number.isFinite(hours) && hours >= 0 ? hours : 24;
}

/** The last change noted for incremental marking (0 when none). */
function lastNotedChange(store: SearchIndexStore): number {
  return Number(store.db.prepare('SELECT coalesce(max(id), 0) FROM dup_dirty').pluck().get() ?? 0);
}

/**
 * Each key written after change `upTo` (while the pass ran), with its URL group's size as of `upTo`: its size now less
 * the rows those writes added. Synchronous, so nothing is written between the two reads.
 */
function keySizesAsOf(store: SearchIndexStore, upTo: number): Map<string, number> {
  const late = new Map<string, number>();
  for (const entry of store.db.prepare('SELECT job_key AS k, delta AS d FROM dup_dirty WHERE id > ?').iterate(upTo) as Iterable<{ k: string; d: number }>) {
    late.set(entry.k, (late.get(entry.k) ?? 0) + entry.d);
  }
  const keySize = store.db.prepare('SELECT count(*) FROM jobs WHERE job_key = ?').pluck();
  for (const [key, added] of late) late.set(key, Number(keySize.get(key)) - added);
  return late;
}

const copiesIn = (size: number) => Math.max(size - 1, 0);

/** The URL group's kept row is the earliest-declared component's (the first of equals, in component_id order). */
function urlGroupDuplicates(group: ReadonlyArray<{ c: number; rid: number }>, rankOf: (componentId: number) => number, out: Set<number>): void {
  if (group.length <= 1) return;
  const keep = group.reduce((best, row) => (rankOf(row.c) < rankOf(best.c) ? row : best));
  for (const row of group) if (row !== keep) out.add(row.rid);
}

/** A fingerprint group's re-listings: among rows not URL duplicates, those outside the most authoritative component. */
function fingerprintGroupRelistings(group: ReadonlyArray<{ c: number; rid: number }>, urlDuplicates: ReadonlySet<number>,
  rankOf: (componentId: number) => number, out: Set<number>): void {
  const live = group.filter((row) => !urlDuplicates.has(row.rid));
  if (live.length > 1 && live.some((row) => row.c !== live[0].c)) {
    const bestRank = Math.min(...live.map((row) => rankOf(row.c)));
    for (const row of live) if (rankOf(row.c) > bestRank) out.add(row.rid);
  }
}

function componentRanks(store: SearchIndexStore, ranking: ComponentRanking) {
  const relisting = new Map<number, number>();
  return {
    declarationRankOf: (id: number) => ranking.declarationRank(store.componentNameOf(id) ?? ''),
    relistingRankOf: (id: number) => {
      let rank = relisting.get(id);
      if (rank === undefined) relisting.set(id, rank = ranking.relistingRank(store.componentNameOf(id) ?? ''));
      return rank;
    },
  };
}

/** Writes the flags in chunks with the event loop free between them; `finish` runs inside the last chunk's transaction. */
async function applyDuplicateFlags(store: SearchIndexStore, toSet: readonly number[], toClear: readonly number[], finish: () => void): Promise<void> {
  const setDup = store.db.prepare('UPDATE jobs SET dup = ? WHERE rid = ?');
  const batches = Math.max(1, Math.ceil(Math.max(toSet.length, toClear.length) / DUPLICATE_SCAN_CHUNK));
  for (let batch = 0; batch < batches; batch += 1) {
    const start = batch * DUPLICATE_SCAN_CHUNK;
    store.db.transaction(() => {
      for (const rid of toSet.slice(start, start + DUPLICATE_SCAN_CHUNK)) setDup.run(1, rid);
      for (const rid of toClear.slice(start, start + DUPLICATE_SCAN_CHUNK)) setDup.run(0, rid);
      if (batch === batches - 1) finish();
    })();
    await yieldToEventLoop();
  }
}

/**
 * Flags duplicates (dup = 1) the way the pool dropped them: a URL several components scraped stays
 * with the earliest-declared component; a role (company + title + city) listed by several components
 * stays with the most authoritative one (employer ATS > niche board > aggregator). Jobs from the same
 * component are never collapsed. Re-marks only what changed since the last pass when it can (see above).
 */
export async function markDuplicates(store: SearchIndexStore, ranking: ComponentRanking, options: { full?: boolean } = {}): Promise<DuplicateSummary> {
  const started = Date.now();
  const tracking = store.tracksDuplicateChanges();
  const signature = rankingSignature(store, ranking);
  const upTo = tracking ? lastNotedChange(store) : 0;
  const state = tracking ? readDuplicateState(store) : null;
  const hours = fullPassHours();
  let fullBecause: string | null = null;
  if (options.full) fullBecause = 'asked';
  else if (process.env.SEARCH_INDEX_FULL_DUPLICATES === 'true') fullBecause = 'SEARCH_INDEX_FULL_DUPLICATES';
  else if (!tracking) fullBecause = 'changes not tracked';
  else if (!state) fullBecause = 'no earlier pass';
  else if (state.ranking !== signature) fullBecause = 'ranking changed';
  else if (hours > 0 && started - state.fullAtMs >= hours * 3_600_000) fullBecause = `last full pass over ${hours} h ago`;
  if (!fullBecause && state) {
    const result = await markDuplicatesIncremental(store, ranking, state, upTo, started);
    if (result) return result;
    fullBecause = `over ${DUPLICATE_INCREMENTAL_MAX} keys changed`;
  }
  return markDuplicatesFull(store, ranking, tracking ? { signature, upTo } : null, fullBecause ?? 'asked', started);
}

async function markDuplicatesFull(store: SearchIndexStore, ranking: ComponentRanking, track: { signature: string; upTo: number } | null,
  fullBecause: string, started: number): Promise<DuplicateSummary> {
  const { declarationRankOf, relistingRankOf } = componentRanks(store, ranking);
  const urlDuplicates = new Set<number>();
  // The size of each URL group of more than one row as walked (for the count as of `upTo`, when changes are tracked).
  const walkedSizes = new Map<string, number>();

  // 1. Same URL: walk the (job_key, component_id) index in order; groups of equal keys are adjacent.
  const urlChunk = store.db.prepare(`SELECT job_key AS k, component_id AS c, rid FROM jobs
    WHERE (job_key, component_id) > (?, ?) ORDER BY job_key, component_id LIMIT ${DUPLICATE_SCAN_CHUNK}`);
  let group: Array<{ c: number; rid: number }> = [];
  let groupKey: string | null = null;
  const closeUrlGroup = () => {
    if (track && groupKey !== null && group.length > 1) walkedSizes.set(groupKey, group.length);
    urlGroupDuplicates(group, declarationRankOf, urlDuplicates);
    group = [];
  };
  let lastKey = '';
  let lastComponent = -1;
  for (;;) {
    const rows = urlChunk.all(lastKey, lastComponent) as Array<{ k: string; c: number; rid: number }>;
    if (rows.length === 0) break;
    for (const row of rows) {
      if (row.k !== groupKey) {
        closeUrlGroup();
        groupKey = row.k;
      }
      group.push({ c: row.c, rid: row.rid });
    }
    lastKey = rows[rows.length - 1].k;
    lastComponent = rows[rows.length - 1].c;
    await yieldToEventLoop();
  }
  closeUrlGroup();

  // 2. Re-listings: walk the (dup_fp, component_id) index; per fingerprint, rows outside the best
  // component (among rows not already URL duplicates) are duplicates.
  const relistings = new Set<number>();
  const fingerprintChunk = store.db.prepare(`SELECT dup_fp AS f, component_id AS c, rid FROM jobs INDEXED BY jobs_by_fingerprint
    WHERE dup_fp IS NOT NULL AND (dup_fp, component_id, rid) > (?, ?, ?) ORDER BY dup_fp, component_id, rid LIMIT ${DUPLICATE_SCAN_CHUNK}`);
  let fingerprintGroup: Array<{ c: number; rid: number }> = [];
  let groupFingerprint: number | null = null;
  const closeFingerprintGroup = () => {
    fingerprintGroupRelistings(fingerprintGroup, urlDuplicates, relistingRankOf, relistings);
    fingerprintGroup = [];
  };
  let lastFingerprint = -1;
  lastComponent = -1;
  let lastRid = -1;
  for (;;) {
    const rows = fingerprintChunk.all(lastFingerprint, lastComponent, lastRid) as Array<{ f: number; c: number; rid: number }>;
    if (rows.length === 0) break;
    for (const row of rows) {
      if (row.f !== groupFingerprint) {
        closeFingerprintGroup();
        groupFingerprint = row.f;
      }
      fingerprintGroup.push({ c: row.c, rid: row.rid });
    }
    const last = rows[rows.length - 1];
    lastFingerprint = last.f;
    lastComponent = last.c;
    lastRid = last.rid;
    await yieldToEventLoop();
  }
  closeFingerprintGroup();

  // 3. Apply only what changed (and, with changes tracked, forget the ones before the walk and note the state).
  const flagged = new Set(store.db.prepare('SELECT rid FROM jobs INDEXED BY jobs_duplicates WHERE dup = 1').pluck().all() as number[]);
  const duplicates = new Set([...urlDuplicates, ...relistings]);
  const toSet = [...duplicates].filter((rid) => !flagged.has(rid));
  const toClear = [...flagged].filter((rid) => !duplicates.has(rid));
  await applyDuplicateFlags(store, toSet, toClear, () => {
    if (!track) return;
    let urlDuplicatesAsOf = urlDuplicates.size;
    for (const [key, size] of keySizesAsOf(store, track.upTo)) urlDuplicatesAsOf += copiesIn(size) - copiesIn(walkedSizes.get(key) ?? 1);
    store.db.prepare('DELETE FROM dup_dirty WHERE id <= ?').run(track.upTo);
    const next: DuplicateState = { ranking: track.signature, fullAtMs: Date.now(), urlDuplicates: urlDuplicatesAsOf };
    store.setMeta(DUPLICATE_STATE_META, JSON.stringify(next));
  });
  return {
    urlDuplicates: urlDuplicates.size, relistings: relistings.size, changed: toSet.length + toClear.length, ms: Date.now() - started,
    mode: 'full', fullBecause,
  };
}

/**
 * Re-marks the groups the changes noted up to `upTo` touch; null (nothing written) when more keys changed than an
 * incremental pass is worth.
 */
async function markDuplicatesIncremental(store: SearchIndexStore, ranking: ComponentRanking, state: DuplicateState, upTo: number,
  started: number): Promise<DuplicateSummary | null> {
  const { declarationRankOf, relistingRankOf } = componentRanks(store, ranking);
  // Each key's net change in rows (for the same-URL count), and the fingerprints noted.
  const sizeChange = new Map<string, number>();
  const fingerprints = new Set<number>();
  for (const entry of store.db.prepare('SELECT job_key AS k, dup_fp AS f, delta AS d FROM dup_dirty WHERE id <= ?').iterate(upTo) as Iterable<{ k: string; f: number | null; d: number }>) {
    sizeChange.set(entry.k, (sizeChange.get(entry.k) ?? 0) + entry.d);
    if (entry.f !== null) fingerprints.add(entry.f);
    if (sizeChange.size > DUPLICATE_INCREMENTAL_MAX) return null;
  }

  const keyGroup = store.db.prepare('SELECT component_id AS c, rid, dup_fp AS f, dup AS d FROM jobs WHERE job_key = ? ORDER BY component_id');
  const fingerprintGroup = store.db.prepare(`SELECT component_id AS c, rid, job_key AS k, dup AS d FROM jobs INDEXED BY jobs_by_fingerprint
    WHERE dup_fp = ? ORDER BY component_id, rid`);
  const urlDuplicates = new Set<number>();
  const keysRead = new Set<string>();
  const readKeyGroup = (key: string) => {
    keysRead.add(key);
    const rows = keyGroup.all(key) as Array<{ c: number; rid: number; f: number | null; d: number }>;
    urlGroupDuplicates(rows, declarationRankOf, urlDuplicates);
    return rows;
  };
  // The rows whose flag this pass decides, with the flag they have now.
  const current = new Map<number, number>();

  // 1. The URL groups of the keys noted; their rows' fingerprints join the ones to re-mark.
  const readSizes = new Map<string, number>();
  let done = 0;
  for (const key of sizeChange.keys()) {
    const rows = readKeyGroup(key);
    readSizes.set(key, rows.length);
    for (const row of rows) {
      current.set(row.rid, row.d);
      if (row.f !== null) fingerprints.add(row.f);
    }
    if (++done % DUPLICATE_GROUP_CHUNK === 0) await yieldToEventLoop();
  }

  // 2. Those fingerprint groups, with the URL status of each of their rows (from its own URL group).
  const relistings = new Set<number>();
  done = 0;
  for (const fingerprint of fingerprints) {
    const rows = fingerprintGroup.all(fingerprint) as Array<{ c: number; rid: number; k: string; d: number }>;
    for (const row of rows) {
      current.set(row.rid, row.d);
      if (!keysRead.has(row.k)) readKeyGroup(row.k);
    }
    fingerprintGroupRelistings(rows, urlDuplicates, relistingRankOf, relistings);
    if (++done % DUPLICATE_GROUP_CHUNK === 0) await yieldToEventLoop();
  }

  // 3. Apply what changed among those rows, forget the changes covered, and note the count as of `upTo`.
  const toSet: number[] = [];
  const toClear: number[] = [];
  for (const [rid, flag] of current) {
    const duplicate = urlDuplicates.has(rid) || relistings.has(rid);
    if (duplicate && flag !== 1) toSet.push(rid);
    else if (!duplicate && flag === 1) toClear.push(rid);
  }
  let urlDuplicatesAsOf = state.urlDuplicates;
  await applyDuplicateFlags(store, toSet, toClear, () => {
    const late = keySizesAsOf(store, upTo);
    for (const [key, change] of sizeChange) {
      const size = late.get(key) ?? readSizes.get(key) ?? 0;
      urlDuplicatesAsOf += copiesIn(size) - copiesIn(size - change);
    }
    store.db.prepare('DELETE FROM dup_dirty WHERE id <= ?').run(upTo);
    store.setMeta(DUPLICATE_STATE_META, JSON.stringify({ ...state, urlDuplicates: urlDuplicatesAsOf } satisfies DuplicateState));
  });
  // Every flag is a full pass's now, and the two kinds never overlap: re-listings are the flagged rows that aren't copies.
  const flaggedCount = Number(store.db.prepare('SELECT count(*) FROM jobs INDEXED BY jobs_duplicates WHERE dup = 1').pluck().get());
  return {
    urlDuplicates: urlDuplicatesAsOf, relistings: flaggedCount - urlDuplicatesAsOf, changed: toSet.length + toClear.length,
    ms: Date.now() - started, mode: 'incremental',
  };
}

export interface RebucketSummary {
  checked: number;
  moved: number;
  ms: number;
}

/**
 * Moves every job whose bucket under the current location rules (bucketFor) differs from the one it
 * was indexed into, duplicates included. Buckets are fixed when a job is indexed, and unchanged jobs
 * aren't re-indexed when scraped again, so without this a change to country detection would only
 * reach new postings.
 */
export async function rebucketJobs(store: SearchIndexStore, bucketFor: (row: BucketedJobRow) => string): Promise<RebucketSummary> {
  const started = Date.now();
  const readChunk = store.db.prepare(`SELECT rid, level, company, location, remote, type FROM jobs
    WHERE rid > ? ORDER BY rid LIMIT ${REBUCKET_SCAN_CHUNK}`);
  const misplaced: number[] = [];
  let checked = 0;
  let lastRid = -1;
  for (;;) {
    const rows = readChunk.all(lastRid) as BucketedJobRow[];
    if (rows.length === 0) break;
    lastRid = rows[rows.length - 1].rid;
    for (const row of rows) {
      if (bucketFor(row) !== store.bucketNameOf(ridBucketId(row.rid))) misplaced.push(row.rid);
    }
    checked += rows.length;
    await yieldToEventLoop();
  }
  let moved = 0;
  for (let start = 0; start < misplaced.length; start += REBUCKET_MOVE_CHUNK) {
    moved += store.moveToBuckets(misplaced.slice(start, start + REBUCKET_MOVE_CHUNK), bucketFor);
    await yieldToEventLoop();
  }
  return { checked, moved, ms: Date.now() - started };
}

/** One kept (non-duplicate) job as index scans see it. */
export interface IndexScanRow {
  rid: number;
  component_id: number;
  job_key: string;
  employer_key: string;
  company: string;
  title: string;
  location: string;
  remote: string;
  type: string;
  source: string | null;
  flags: number;
  posted_ms: number | null;
  seen_ms: number;
  lat: number | null;
  lon: number | null;
}

export interface IndexScanContext {
  componentName: string;
  /**
   * JobStaleness.ts's full rules (unseen for 45 days, or an old posting not re-confirmed recently):
   * what the in-memory pool left out, so the background AI queue keeps skipping these.
   */
  stale: boolean;
  /** Unseen by any scrape for 45 days: what search shows as stale (zero freshness). */
  unseen: boolean;
}

export interface IndexScanCollector {
  add(row: IndexScanRow, context: IndexScanContext): void;
}

function isStale(row: IndexScanRow, policy: JobStalenessPolicy | null, nowMs: number): boolean {
  if (!policy) return false;
  const unseenForMs = nowMs - row.seen_ms;
  if (unseenForMs > policy.unseenAfterMs) return true;
  if (row.posted_ms === null || row.posted_ms > nowMs) return false;
  const postingAgeMs = nowMs - row.posted_ms;
  if (postingAgeMs > policy.maxOpenMs) return true;
  return postingAgeMs > policy.maxPostingAgeMs && unseenForMs > policy.recentlySeenMs;
}

/** Feeds every kept job to the collectors, in rid order (best AI score first within a bucket). */
export async function scanIndex(store: SearchIndexStore, collectors: readonly IndexScanCollector[], options: { yieldBetweenChunks?: boolean } = {}): Promise<{ rows: number; ms: number }> {
  const started = Date.now();
  const policy = getJobStalenessPolicy();
  const unseenAfterMs = getUnseenStaleAfterMs();
  const nowMs = Date.now();
  const readChunk = store.db.prepare(`SELECT rid, component_id, job_key, employer_key, company, title, location, remote, type, source, flags,
    posted_ms, seen_ms, lat, lon FROM jobs WHERE rid > ? AND dup = 0 ORDER BY rid LIMIT ${SCAN_CHUNK}`);
  let lastRid = -1;
  let count = 0;
  for (;;) {
    const chunkStarted = performance.now();
    const rows = readChunk.all(lastRid) as IndexScanRow[];
    if (rows.length === 0) break;
    lastRid = rows[rows.length - 1].rid;
    for (const row of rows) {
      const context = {
        componentName: store.componentNameOf(row.component_id) ?? '',
        stale: isStale(row, policy, nowMs),
        unseen: nowMs - row.seen_ms > unseenAfterMs,
      };
      for (const collector of collectors) collector.add(row, context);
    }
    count += rows.length;
    // A duty cycle (2026-11-03: the maintenance walk held the main thread ~80% of a minute-long pass and searches queued behind
    // it): rest about as long as the chunk took (1-50 ms), so at most half the thread goes to the scan and a request waits
    // for one short chunk, not a run of them.
    if (options.yieldBetweenChunks !== false) await rest(Math.min(50, Math.max(1, Math.round(performance.now() - chunkStarted))));
  }
  return { rows: count, ms: Date.now() - started };
}
