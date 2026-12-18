import Database from 'better-sqlite3';
import { refuseLiveDatabase } from '../database/liveDatabaseGuard.js';
import { LIVE_SEARCH_INDEX_FILE } from './searchIndexPaths.js';
import { decodeHaystack, encodeHaystack, type TokenSegment } from './haystack.js';
import { SCORE_LEVELS, type IndexedJobDocument } from './jobDocument.js';
import { FLAG_CLOSED } from './indexedJobInfo.js';
import { jobSeniorityCode } from './seniority.js';
import type { IndexedPay } from '../salary/IndexedPay.js';

// The search index: a separate SQLite file (node:sqlite is built without FTS5, so this one uses
// better-sqlite3). Every job gets a 64-bit rid = bucket * 2^40 + (1023 - level) * 2^30 + (2^30 - n),
// so inside a bucket (a country, 'remote', 'multi', 'unknown') rids run from the best AI score down,
// newest first within a score level. "MATCH ... AND rid in bucket ORDER BY rid LIMIT k" therefore
// returns the k best-scored matches and stops early. The gaps let jobs be added or moved without
// renumbering anything else.
//
// Besides jobs, the file holds data derived from them (company summaries, search suggestions, the
// tag cloud), rebuilt after each scrape run so the server never has to walk every job itself.

export const SEARCH_INDEX_SCHEMA_VERSION = '4';
/** How old a job's last-seen time may get before seeing it again rewrites it (2026-10-06: a 300k re-save had rewritten every row). */
export const SEEN_REFRESH_MS = 6 * 60 * 60 * 1000;
/** The triggers that note rows' duplicate-marking changes in dup_dirty (trackDuplicateChanges). */
const DUPLICATE_TRIGGERS = ['jobs_dup_dirty_insert', 'jobs_dup_dirty_delete', 'jobs_dup_dirty_update'];
/** Meta key of the last duplicate pass's state (maintenance.ts markDuplicates); absent: the next pass is a full one. */
export const DUPLICATE_STATE_META = 'duplicate_state';
const BUCKET_SHIFT = 2 ** 40;
const LEVEL_SHIFT = 2 ** 30;
const TITLE_WEIGHT = 10;

export function bucketRidRange(bucketId: number): [number, number] {
  return [bucketId * BUCKET_SHIFT, (bucketId + 1) * BUCKET_SHIFT];
}

/** The rids of one score level of a bucket (`level` as stored in level_seq: higher is better), best first. */
export function levelRidRange(bucketId: number, level: number): [number, number] {
  const low = bucketId * BUCKET_SHIFT + (SCORE_LEVELS - 1 - level) * LEVEL_SHIFT;
  return [low, low + LEVEL_SHIFT];
}

/** 0 for the best score level; comparable across buckets. */
export function ridScoreRank(rid: number): number {
  return Math.floor((rid % BUCKET_SHIFT) / LEVEL_SHIFT);
}

export function ridBucketId(rid: number): number {
  return Math.floor(rid / BUCKET_SHIFT);
}

/** One job row as search reads it (everything but the per-job terms is plain columns). */
export interface IndexedJobRow {
  rid: number;
  component_id: number;
  job_key: string;
  bucket_id: number;
  level: number;
  flags: number;
  employer_key: string;
  posted_ms: number | null;
  seen_ms: number;
  title: string;
  company: string;
  location: string;
  remote: string;
  type: string;
  source: string | null;
  url: string | null;
  posted: string | null;
  lat: number | null;
  lon: number | null;
  description_country: string | null;
  dup_fp: number | null;
  /** 1 when another indexed row is the same job (see maintenance.ts markDuplicates); search skips it. */
  dup: number;
  /** The job's level for the seniority filter (seniority.ts SENIORITY_CODE), 0 when the posting doesn't say. */
  seniority: number;
  /** The posting's pay (salary/IndexedPay.ts, 2026-10-17); null when it gave none, or the row predates the columns and
   * backfillPay hasn't reached it. */
  pay_min: number | null;
  pay_max: number | null;
  pay_currency: string | null;
  pay_period: string | null;
  pay_source: string | null;
  haystack: Buffer;
}

export const JOB_ROW_COLUMNS = `rid, component_id, job_key, bucket_id, level, flags, employer_key, posted_ms, seen_ms, title, company,
  location, remote, type, source, url, posted, lat, lon, description_country, dup_fp, dup, seniority, pay_min, pay_max, pay_currency,
  pay_period, pay_source, haystack`;

interface StoredJobRow {
  rid: number;
  bucket_id: number;
  level: number;
  haystack: Buffer;
}

/** What a job's bucket is worked out from (jobDocument.ts storedJobBucket). */
export interface BucketedJobRow {
  rid: number;
  level: number;
  company: string;
  location: string;
  remote: string;
  type: string;
}

const TERM_LOOKUP_CHUNK = 50_000;
/** Pages of FTS b-tree merging per mergeStep: ~10ms. */
const FTS_MERGE_PAGES = 64;
// FTS5 fails every write with SQLITE_FULL once an index has 2,000 segments. Each commit adds one, and
// mergeStep folds them together; if a burst of saves outruns it, a level with this many segments is
// merged inside the commit instead (small at level 0, so the stall is short).
const FTS_CRISIS_MERGE = 64;

export interface SearchIndexStoreOptions {
  /** One-off full builds: no journal, no fsync, unbounded vocabulary cache. */
  bulk?: boolean;
  readonly?: boolean;
}

/** A write that lost a row-number race with another process. */
function isRidConflict(error: unknown): boolean {
  return String((error as { message?: unknown } | null)?.message ?? '').includes('UNIQUE constraint failed: jobs.rid');
}

export class SearchIndexStore {
  readonly db: Database.Database;
  private readonly bucketIds = new Map<string, number>();
  private readonly bucketNames = new Map<number, string>();
  private readonly componentIds = new Map<string, number>();
  private readonly componentNames = new Map<number, string>();
  private readonly levelUsed = new Map<number, number>();
  private readonly dirtyLevels = new Set<number>();
  private readonly termIds = new Map<string, number>();
  private readonly termCacheLimit: number;
  private readonly docCountDelta = new Map<number, number>();

  private readonly statements: {
    termId: Database.Statement;
    insertTerm: Database.Statement;
    termById: Database.Statement;
    termStatsById: Database.Statement;
    termsById: Database.Statement;
    bumpDocCount: Database.Statement;
    jobByKey: Database.Statement;
    insertJob: Database.Statement;
    seniorityBatch: Database.Statement;
    payBatch: Database.Statement;
    setPay: Database.Statement;
    setSeniority: Database.Statement;
    updateJob: Database.Statement;
    setClosed: Database.Statement;
    moveJob: Database.Statement;
    rebucketJob: Database.Statement;
    jobForRebucket: Database.Statement;
    deleteJob: Database.Statement;
    insertFts: Database.Statement;
    deleteFts: Database.Statement;
    saveLevel: Database.Statement;
    setMeta: Database.Statement;
    getMeta: Database.Statement;
    employerJobs: Database.Statement;
    touchState: Database.Statement;
    touchSeen: Database.Statement;
    ftsMerge: Database.Statement;
    totalChanges: Database.Statement;
  };

  /** Called after each write that changed the FTS index (the server then merges it: mergeStep). */
  onFtsWrite: (() => void) | null = null;

  constructor(file: string, options: SearchIndexStoreOptions = {}) {
    refuseLiveDatabase(file, LIVE_SEARCH_INDEX_FILE);
    this.db = new Database(file, { readonly: options.readonly === true });
    this.termCacheLimit = options.bulk ? Number.POSITIVE_INFINITY : 300_000;
    if (options.bulk) {
      this.db.pragma('journal_mode = OFF');
      this.db.pragma('synchronous = OFF');
    } else if (!options.readonly) {
      this.db.pragma('journal_mode = WAL');
      this.db.pragma('synchronous = NORMAL');
    }
    this.db.pragma('cache_size = -131072');
    this.db.pragma('mmap_size = 4294967296');
    this.db.pragma('busy_timeout = 5000');
    if (!options.readonly) this.createSchema(options.bulk === true);
    // FTS5 merges its b-trees inside the writing transaction, and at this index's size one merge
    // can hold the server for most of a minute; servers merge in short steps instead (mergeStep).
    // The options are stored in the index; a build keeps the defaults and optimizes at the end.
    if (!options.readonly && !options.bulk) {
      this.db.exec("INSERT INTO jobs_fts (jobs_fts, rank) VALUES ('automerge', 0)");
      this.db.exec(`INSERT INTO jobs_fts (jobs_fts, rank) VALUES ('crisismerge', ${FTS_CRISIS_MERGE})`);
    }

    this.loadState();

    this.statements = {
      termId: this.db.prepare('SELECT id FROM vocab WHERE term = ?').pluck(),
      insertTerm: this.db.prepare('INSERT INTO vocab (term, doc_count) VALUES (?, 0) RETURNING id').pluck(),
      termById: this.db.prepare('SELECT term FROM vocab WHERE id = ?').pluck(),
      termStatsById: this.db.prepare('SELECT term, doc_count AS docCount FROM vocab WHERE id = ?'),
      termsById: this.db.prepare('SELECT id, term FROM vocab WHERE id IN (SELECT value FROM json_each(?))'),
      bumpDocCount: this.db.prepare('UPDATE vocab SET doc_count = doc_count + ? WHERE id = ?'),
      jobByKey: this.db.prepare('SELECT rid, bucket_id, level, haystack FROM jobs WHERE job_key = ? AND component_id = ?'),
      insertJob: this.db.prepare(`INSERT INTO jobs (rid, component_id, job_key, bucket_id, level, flags, employer_key, employer_alias_key,
          posted_ms, seen_ms, content_hash, title, company, location, remote, type, source, url, posted, lat, lon, description_country, dup_fp,
          seniority, pay_min, pay_max, pay_currency, pay_period, pay_source, haystack)
        VALUES (@rid, @componentId, @jobKey, @bucketId, @level, @flags, @employerKey, @employerAliasKey, @postedMs, @seenMs, @contentHash,
          @title, @company, @location, @remote, @type, @source, @url, @posted, @lat, @lon, @descriptionCountry, @dupFingerprint, @seniority,
          @payMin, @payMax, @payCurrency, @payPeriod, @paySource, @haystack)`),
      updateJob: this.db.prepare(`UPDATE jobs SET flags = @flags, employer_key = @employerKey, employer_alias_key = @employerAliasKey,
          posted_ms = @postedMs, seen_ms = @seenMs, content_hash = @contentHash, title = @title, company = @company, location = @location,
          remote = @remote, type = @type, source = @source, url = @url, posted = @posted, lat = @lat, lon = @lon,
          description_country = @descriptionCountry, dup_fp = @dupFingerprint, seniority = @seniority, pay_min = @payMin, pay_max = @payMax,
          pay_currency = @payCurrency, pay_period = @payPeriod, pay_source = @paySource, haystack = @haystack
        WHERE rid = @rid`),
      seniorityBatch: this.db.prepare('SELECT rid, title FROM jobs WHERE rid > ? ORDER BY rid LIMIT ?'),
      setSeniority: this.db.prepare('UPDATE jobs SET seniority = ? WHERE rid = ? AND seniority = 0'),
      payBatch: this.db.prepare(`SELECT j.rid, c.name AS componentName, j.job_key AS jobKey FROM jobs j JOIN components c ON c.id = j.component_id
        WHERE j.rid > ? ORDER BY j.rid LIMIT ?`),
      setPay: this.db.prepare(`UPDATE jobs SET pay_min = @payMin, pay_max = @payMax, pay_currency = @payCurrency, pay_period = @payPeriod,
        pay_source = @paySource WHERE rid = @rid`),
      setClosed: this.db.prepare(`UPDATE jobs SET flags = CASE WHEN @closed THEN flags | ${FLAG_CLOSED} ELSE flags & ~${FLAG_CLOSED} END
        WHERE job_key = @jobKey AND component_id = @componentId`),
      moveJob: this.db.prepare('UPDATE jobs SET rid = ?, level = ? WHERE rid = ?'),
      rebucketJob: this.db.prepare('UPDATE jobs SET rid = ?, bucket_id = ? WHERE rid = ?'),
      jobForRebucket: this.db.prepare('SELECT rid, bucket_id, level, company, location, remote, type, haystack FROM jobs WHERE rid = ?'),
      touchState: this.db.prepare('SELECT rid, level, content_hash, seen_ms FROM jobs WHERE job_key = ? AND component_id = ?'),
      touchSeen: this.db.prepare('UPDATE jobs SET seen_ms = ? WHERE rid = ?'),
      // The page count goes in the SQL: FTS5 wants an integer, and bound JS numbers arrive as REAL.
      ftsMerge: this.db.prepare(`INSERT INTO jobs_fts (jobs_fts, rank) VALUES ('merge', ${FTS_MERGE_PAGES})`),
      totalChanges: this.db.prepare('SELECT total_changes()').pluck(),
      deleteJob: this.db.prepare('DELETE FROM jobs WHERE rid = ?'),
      insertFts: this.db.prepare('INSERT INTO jobs_fts (rowid, body) VALUES (?, ?)'),
      deleteFts: this.db.prepare('DELETE FROM jobs_fts WHERE rowid = ?'),
      saveLevel: this.db.prepare('INSERT INTO level_seq (bucket_id, level, used) VALUES (?, ?, ?) ON CONFLICT (bucket_id, level) DO UPDATE SET used = excluded.used'),
      setMeta: this.db.prepare('INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value'),
      getMeta: this.db.prepare('SELECT value FROM meta WHERE key = ?').pluck(),
      employerJobs: this.db.prepare(`SELECT rid, level, employer_key, haystack FROM jobs WHERE employer_key = @employerKey
        UNION SELECT rid, level, employer_key, haystack FROM jobs WHERE employer_alias_key = @aliasKey AND @aliasKey != ''`),
    };
  }

  private createSchema(bulk: boolean): void {
    // An index from another schema version is rejected before anything in it changes.
    this.db.exec('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)');
    const version = this.db.prepare('SELECT value FROM meta WHERE key = ?').pluck().get('schema_version') as string | undefined;
    if (version && version !== SEARCH_INDEX_SCHEMA_VERSION) {
      throw new Error(`Search index schema ${version} doesn't match ${SEARCH_INDEX_SCHEMA_VERSION}; rebuild it (npm run search-index:build).`);
    }
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS buckets (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
      CREATE TABLE IF NOT EXISTS components (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
      CREATE TABLE IF NOT EXISTS vocab (id INTEGER PRIMARY KEY, term TEXT NOT NULL UNIQUE, doc_count INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE IF NOT EXISTS level_seq (bucket_id INTEGER NOT NULL, level INTEGER NOT NULL, used INTEGER NOT NULL,
        PRIMARY KEY (bucket_id, level)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS jobs (
        rid INTEGER PRIMARY KEY,
        component_id INTEGER NOT NULL,
        job_key TEXT NOT NULL,
        bucket_id INTEGER NOT NULL,
        level INTEGER NOT NULL,
        flags INTEGER NOT NULL,
        employer_key TEXT NOT NULL,
        employer_alias_key TEXT NOT NULL,
        posted_ms INTEGER,
        seen_ms INTEGER NOT NULL,
        content_hash INTEGER NOT NULL,
        title TEXT NOT NULL,
        company TEXT NOT NULL,
        location TEXT NOT NULL,
        remote TEXT NOT NULL,
        type TEXT NOT NULL,
        source TEXT,
        url TEXT,
        posted TEXT,
        lat REAL,
        lon REAL,
        description_country TEXT,
        dup_fp INTEGER,
        dup INTEGER NOT NULL DEFAULT 0,
        seniority INTEGER NOT NULL DEFAULT 0,
        haystack BLOB NOT NULL
      );
      CREATE UNIQUE INDEX IF NOT EXISTS jobs_by_key ON jobs (job_key, component_id);
      CREATE INDEX IF NOT EXISTS jobs_by_employer ON jobs (employer_key);
      CREATE INDEX IF NOT EXISTS jobs_by_employer_alias ON jobs (employer_alias_key);
      CREATE INDEX IF NOT EXISTS jobs_by_fingerprint ON jobs (dup_fp, component_id) WHERE dup_fp IS NOT NULL;
      CREATE INDEX IF NOT EXISTS jobs_duplicates ON jobs (rid) WHERE dup = 1;
      CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(body, content='', contentless_delete=1, detail='none',
        tokenize='unicode61 remove_diacritics 0');

      CREATE TABLE IF NOT EXISTS employers (
        id INTEGER PRIMARY KEY,
        employer_key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        job_count INTEGER NOT NULL,
        remote_count INTEGER NOT NULL,
        hybrid_count INTEGER NOT NULL,
        onsite_count INTEGER NOT NULL,
        sample_titles TEXT NOT NULL,
        locations TEXT NOT NULL
      );
      CREATE VIRTUAL TABLE IF NOT EXISTS employers_fts USING fts5(body, content='', contentless_delete=1,
        tokenize='unicode61 remove_diacritics 2');
      CREATE TABLE IF NOT EXISTS suggestions (normalized TEXT NOT NULL, display TEXT NOT NULL, type TEXT NOT NULL, score INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS spelling (word TEXT PRIMARY KEY, score INTEGER NOT NULL) WITHOUT ROWID;
    `);
    this.db.prepare('INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)').run('schema_version', SEARCH_INDEX_SCHEMA_VERSION);
    // The seniority filter (2026-10-04): an index built before it gains the column in place (constant time in SQLite),
    // and backfillSeniority fills it from titles in the background.
    const columns = new Set((this.db.prepare('PRAGMA table_info(jobs)').all() as Array<{ name: string }>).map((column) => column.name));
    if (!columns.has('seniority')) this.db.exec('ALTER TABLE jobs ADD COLUMN seniority INTEGER NOT NULL DEFAULT 0');
    this.db.exec('CREATE INDEX IF NOT EXISTS jobs_by_seniority ON jobs (seniority, rid) WHERE seniority > 0');
    // Rows reset for a rebuild (content_hash 0, indexServer.rebuildResetRows): without this, every maintenance pass read the
    // whole table to find them, holding the server for about two minutes (2026-10-17). Built once (one read of the table).
    this.db.exec('CREATE INDEX IF NOT EXISTS jobs_reset_for_rebuild ON jobs (rid) WHERE content_hash = 0');
    this.trackDuplicateChanges(!bulk);
    // Pay (2026-10-17): the same, filled by backfillPay from the stored postings.
    if (!columns.has('pay_min')) {
      for (const [column, type] of [['pay_min', 'REAL'], ['pay_max', 'REAL'], ['pay_currency', 'TEXT'], ['pay_period', 'TEXT'], ['pay_source', 'TEXT']]) {
        this.db.exec(`ALTER TABLE jobs ADD COLUMN ${column} ${type}`);
      }
      // A new index's rows all get their pay when written: nothing to backfill.
      if (this.db.prepare('SELECT 1 FROM jobs LIMIT 1').get() === undefined) {
        this.db.prepare("INSERT OR REPLACE INTO meta (key, value) VALUES ('pay_backfill_done', '1')").run();
      }
    }
  }

  /**
   * Incremental duplicate marking (maintenance.ts, 2026-10-17): triggers note the job key and fingerprint of every row
   * added, removed, or given another key, component or fingerprint, in dup_dirty, so a maintenance pass re-marks only
   * the groups those touch. A build (bulk) writes without them, and drops the marking state, so the next pass on its
   * file is a full one.
   */
  private trackDuplicateChanges(track: boolean): void {
    this.db.exec('CREATE TABLE IF NOT EXISTS dup_dirty (id INTEGER PRIMARY KEY, job_key TEXT NOT NULL, dup_fp INTEGER, delta INTEGER NOT NULL)');
    if (!track) {
      for (const name of DUPLICATE_TRIGGERS) this.db.exec(`DROP TRIGGER IF EXISTS ${name}`);
      this.db.prepare('DELETE FROM meta WHERE key = ?').run(DUPLICATE_STATE_META);
      return;
    }
    this.db.exec(`
      CREATE TRIGGER IF NOT EXISTS jobs_dup_dirty_insert AFTER INSERT ON jobs BEGIN
        INSERT INTO dup_dirty (job_key, dup_fp, delta) VALUES (NEW.job_key, NEW.dup_fp, 1);
      END;
      CREATE TRIGGER IF NOT EXISTS jobs_dup_dirty_delete AFTER DELETE ON jobs BEGIN
        INSERT INTO dup_dirty (job_key, dup_fp, delta) VALUES (OLD.job_key, OLD.dup_fp, -1);
      END;
      CREATE TRIGGER IF NOT EXISTS jobs_dup_dirty_update AFTER UPDATE OF job_key, component_id, dup_fp ON jobs
        WHEN OLD.job_key IS NOT NEW.job_key OR OLD.component_id IS NOT NEW.component_id OR OLD.dup_fp IS NOT NEW.dup_fp BEGIN
        INSERT INTO dup_dirty (job_key, dup_fp, delta) VALUES (OLD.job_key, OLD.dup_fp, -1);
        INSERT INTO dup_dirty (job_key, dup_fp, delta) VALUES (NEW.job_key, NEW.dup_fp, 1);
      END;
    `);
  }

  /** Whether every write to jobs is noted for incremental duplicate marking (the triggers exist). */
  tracksDuplicateChanges(): boolean {
    const found = this.db.prepare(`SELECT count(*) FROM sqlite_master WHERE type = 'trigger' AND name IN (${DUPLICATE_TRIGGERS.map(() => '?').join(', ')})`)
      .pluck().get(...DUPLICATE_TRIGGERS) as number;
    return found === DUPLICATE_TRIGGERS.length;
  }

  /** Whether every row has had its pay filled from its stored posting (rows written since get it when written). */
  payBackfilled(): boolean {
    return this.getMeta('pay_backfill_done') === '1';
  }

  /** The next `batch` rows for backfillPay, after the last one done (meta pay_backfill_rid); [] once done. */
  payBackfillRows(batch: number): Array<{ rid: number; componentName: string; jobKey: string }> {
    if (this.payBackfilled()) return [];
    const after = Number(this.getMeta('pay_backfill_rid') ?? 0);
    return this.statements.payBatch.all(after, batch) as Array<{ rid: number; componentName: string; jobKey: string }>;
  }

  /** Stores pay for backfilled rows and moves the cursor past `lastRid` (or marks it done when nothing was left). */
  storePay(rows: ReadonlyArray<{ rid: number } & IndexedPay>, lastRid: number | null): void {
    this.db.transaction(() => {
      for (const row of rows) this.statements.setPay.run(row);
      if (lastRid === null) this.setMeta('pay_backfill_done', '1');
      else this.setMeta('pay_backfill_rid', String(lastRid));
    })();
  }

  /** Whether every row has had its seniority worked out (rows indexed since the filter came get it when written). */
  seniorityBackfilled(): boolean {
    return this.getMeta('seniority_backfill_done') === '1';
  }

  /**
   * Fills the seniority of rows indexed before the filter existed, from their titles, `batch` rows at a time (resumable:
   * the last rid done is kept in meta). Rows written since keep the level their whole posting gave. Returns how many rows
   * were read; 0 once done.
   */
  backfillSeniority(batch = 20_000): number {
    if (this.seniorityBackfilled()) return 0;
    const after = Number(this.getMeta('seniority_backfill_rid') ?? 0);
    const rows = this.statements.seniorityBatch.all(after, batch) as Array<{ rid: number; title: string }>;
    if (rows.length === 0) {
      this.setMeta('seniority_backfill_done', '1');
      return 0;
    }
    this.db.transaction(() => {
      for (const row of rows) {
        const code = jobSeniorityCode({ name: row.title });
        if (code > 0) this.statements.setSeniority.run(code, row.rid);
      }
      this.setMeta('seniority_backfill_rid', String(rows[rows.length - 1].rid));
    })();
    return rows.length;
  }

  close(): void {
    this.db.close();
  }

  getMeta(key: string): string | undefined {
    return this.statements.getMeta.get(key) as string | undefined;
  }

  setMeta(key: string, value: string): void {
    this.statements.setMeta.run(key, value);
  }

  bucketIdOf(name: string): number | undefined {
    return this.bucketIds.get(name);
  }

  bucketNameOf(id: number): string | undefined {
    return this.bucketNames.get(id);
  }

  allBuckets(): Array<{ id: number; name: string }> {
    return [...this.bucketIds].map(([name, id]) => ({ id, name }));
  }

  componentNameOf(id: number): string | undefined {
    return this.componentNames.get(id);
  }

  componentIdOf(name: string): number | undefined {
    return this.componentIds.get(name);
  }

  private ensureBucket(name: string): number {
    let id = this.bucketIds.get(name);
    if (id === undefined) {
      id = Number(this.db.prepare('INSERT INTO buckets (name) VALUES (?) RETURNING id').pluck().get(name));
      this.bucketIds.set(name, id);
      this.bucketNames.set(id, name);
    }
    return id;
  }

  private ensureComponent(name: string): number {
    let id = this.componentIds.get(name);
    if (id === undefined) {
      id = Number(this.db.prepare('INSERT INTO components (name) VALUES (?) RETURNING id').pluck().get(name));
      this.componentIds.set(name, id);
      this.componentNames.set(id, name);
    }
    return id;
  }

  /** Vocabulary id for a term; with create=false, undefined for unknown terms. */
  termId(term: string, create = true): number | undefined {
    const cached = this.termIds.get(term);
    if (cached !== undefined) return cached;
    let id = this.statements.termId.get(term) as number | undefined;
    if (id === undefined) {
      if (!create) return undefined;
      id = Number(this.statements.insertTerm.get(term));
    }
    if (this.termIds.size >= this.termCacheLimit) this.termIds.clear();
    this.termIds.set(term, id);
    return id;
  }

  termOf(id: number): string | undefined {
    return this.statements.termById.get(id) as string | undefined;
  }

  /** A term and how many indexed jobs hold it (résumé matching's rarity weights). */
  termStats(id: number): { term: string; docCount: number } | undefined {
    return this.statements.termStatsById.get(id) as { term: string; docCount: number } | undefined;
  }

  /**
   * About how many jobs the vocabulary's document counts are over: the build's count (meta 'jobs') or the maintenance
   * pass's corpus total, whichever is larger (rarity weights need only its order of magnitude).
   */
  jobsTotal(): number {
    let corpus = 0;
    try {
      corpus = Number((JSON.parse(this.getMeta('corpus_summary') ?? '{}') as { totalJobs?: number }).totalJobs ?? 0);
    } catch {
      // An unreadable summary: the build's count alone.
    }
    const kept = Math.max(Number(this.getMeta('jobs') ?? 0), corpus);
    // Neither kept (a new or test index): its rows, counted.
    return Math.max(1, kept > 0 ? kept : Number(this.db.prepare('SELECT COUNT(*) FROM jobs').pluck().get()));
  }

  /**
   * The FTS text of stored jobs, rebuilt from their search term ids (the index keeps no job text):
   * what re-inserting a moved job's FTS row needs. Looks the terms up in batches.
   */
  private searchTexts(haystacks: readonly Buffer[]): string[] {
    const idLists = haystacks.map((haystack) => {
      const record = decodeHaystack(haystack);
      return record.subarray(1, 1 + record[0]);
    });
    const wanted = [...new Set(idLists.flatMap((ids) => Array.from(ids)))];
    const terms = new Map<number, string>();
    for (let start = 0; start < wanted.length; start += TERM_LOOKUP_CHUNK) {
      const rows = this.statements.termsById.all(JSON.stringify(wanted.slice(start, start + TERM_LOOKUP_CHUNK))) as Array<{ id: number; term: string }>;
      for (const row of rows) terms.set(row.id, row.term);
    }
    return idLists.map((ids) => Array.from(ids, (id) => terms.get(id) ?? '').filter(Boolean).join(' '));
  }

  private allocateRid(bucketId: number, level: number): number {
    const key = bucketId * SCORE_LEVELS + level;
    const used = (this.levelUsed.get(key) ?? 0) + 1;
    if (used >= LEVEL_SHIFT) throw new Error(`Search index score level ${level} of bucket ${bucketId} is full`);
    this.levelUsed.set(key, used);
    this.dirtyLevels.add(key);
    return bucketId * BUCKET_SHIFT + (SCORE_LEVELS - 1 - level) * LEVEL_SHIFT + (LEVEL_SHIFT - used);
  }

  private segment(fields: Array<{ terms: readonly string[]; weight: number }>): TokenSegment {
    const freqs = new Map<number, number>();
    let docLength = 0;
    for (const field of fields) {
      for (const term of field.terms) {
        const id = this.termId(term)!;
        freqs.set(id, (freqs.get(id) ?? 0) + field.weight);
        docLength += 1;
      }
    }
    const ids = [...freqs.keys()].sort((a, b) => a - b);
    return { ids, freqs: ids.map((id) => freqs.get(id) ?? 0), docLength };
  }

  private encode(doc: IndexedJobDocument): { haystack: Buffer; searchIds: number[] } {
    const searchIds = doc.searchTerms.map((term) => this.termId(term)!).sort((a, b) => a - b);
    const jobSegment = this.segment([
      { terms: doc.titleTerms, weight: TITLE_WEIGHT },
      { terms: doc.descriptionTerms, weight: 1 },
      { terms: doc.typeTerms, weight: 1 },
    ]);
    const titleSegment = this.segment([{ terms: doc.titleTerms, weight: TITLE_WEIGHT }]);
    const exactTitleIds = [...new Set(doc.exactTitleTerms.map((term) => this.termId(term)!))].sort((a, b) => a - b);
    return { haystack: encodeHaystack(searchIds, jobSegment, titleSegment, exactTitleIds), searchIds };
  }

  private countDocs(searchIds: Iterable<number>, delta: number): void {
    for (const id of searchIds) this.docCountDelta.set(id, (this.docCountDelta.get(id) ?? 0) + delta);
  }

  private flushCounters(): void {
    for (const [id, delta] of this.docCountDelta) if (delta !== 0) this.statements.bumpDocCount.run(delta, id);
    this.docCountDelta.clear();
    for (const key of this.dirtyLevels) {
      this.statements.saveLevel.run(Math.floor(key / SCORE_LEVELS), key % SCORE_LEVELS, this.levelUsed.get(key) ?? 0);
    }
    this.dirtyLevels.clear();
  }

  private removeRow(row: StoredJobRow): void {
    const record = decodeHaystack(row.haystack);
    this.countDocs(record.subarray(1, 1 + record[0]), -1);
    this.statements.deleteFts.run(row.rid);
    this.statements.deleteJob.run(row.rid);
  }

  /** Buckets, components and rid counters as stored: at open, and after a write rolled back. */
  private loadState(): void {
    this.bucketIds.clear();
    this.bucketNames.clear();
    this.componentIds.clear();
    this.componentNames.clear();
    this.levelUsed.clear();
    for (const row of this.db.prepare('SELECT id, name FROM buckets').all() as Array<{ id: number; name: string }>) {
      this.bucketIds.set(row.name, row.id);
      this.bucketNames.set(row.id, row.name);
    }
    for (const row of this.db.prepare('SELECT id, name FROM components').all() as Array<{ id: number; name: string }>) {
      this.componentIds.set(row.name, row.id);
      this.componentNames.set(row.id, row.name);
    }
    for (const row of this.db.prepare('SELECT bucket_id, level, used FROM level_seq').all() as Array<{ bucket_id: number; level: number; used: number }>) {
      this.levelUsed.set(row.bucket_id * SCORE_LEVELS + row.level, row.used);
    }
  }

  /**
   * Runs work in a transaction. If it fails, everything it cached is dropped with the rollback:
   * otherwise a term id or bucket from the rolled-back write would be reused for something else.
   */
  private write(work: () => void): void {
    for (let attempt = 1; ; attempt += 1) {
      try {
        this.db.transaction(work)();
        return;
      } catch (error) {
        this.termIds.clear();
        this.docCountDelta.clear();
        this.dirtyLevels.clear();
        this.loadState();
        // 2026-11-05: another process (the apply layer moving graded employers' jobs) took the row numbers this one counted on. The
        // counters are reloaded above, so the same write allocates fresh ones; without the retry the job was left out of the index until
        // its next scrape ("UNIQUE constraint failed: jobs.rid").
        if (attempt < 3 && isRidConflict(error)) continue;
        throw error;
      }
    }
  }

  /** Adds or refreshes jobs; a job whose bucket or score level changed moves to a new rid. */
  upsert(componentName: string, entries: ReadonlyArray<{ doc: IndexedJobDocument; seenMs: number }>): { inserted: number; updated: number; moved: number } {
    const result = { inserted: 0, updated: 0, moved: 0 };
    if (entries.length === 0) return result;
    this.write(() => {
      const componentId = this.ensureComponent(componentName);
      for (const { doc, seenMs } of entries) {
        const bucketId = this.ensureBucket(doc.bucket);
        const { haystack, searchIds } = this.encode(doc);
        const existing = this.statements.jobByKey.get(doc.jobKey, componentId) as StoredJobRow | undefined;
        const values = {
          componentId,
          jobKey: doc.jobKey,
          bucketId,
          level: doc.level,
          flags: doc.flags,
          employerKey: doc.employerKey,
          employerAliasKey: doc.employerAliasKey,
          postedMs: doc.postedMs,
          seenMs,
          contentHash: doc.contentHash,
          ...doc.fields,
          dupFingerprint: doc.dupFingerprint,
          seniority: doc.seniority,
          haystack,
        };
        let rid: number;
        if (existing && existing.bucket_id === bucketId && existing.level === doc.level) {
          const record = decodeHaystack(existing.haystack);
          this.countDocs(record.subarray(1, 1 + record[0]), -1);
          this.statements.deleteFts.run(existing.rid);
          this.statements.updateJob.run({ ...values, rid: existing.rid });
          rid = existing.rid;
          result.updated += 1;
        } else {
          if (existing) {
            this.removeRow(existing);
            result.moved += 1;
          } else {
            result.inserted += 1;
          }
          rid = this.allocateRid(bucketId, doc.level);
          this.statements.insertJob.run({ ...values, rid });
        }
        this.statements.insertFts.run(rid, doc.searchTerms.join(' '));
        this.countDocs(searchIds, 1);
      }
      this.flushCounters();
    });
    this.onFtsWrite?.();
    return result;
  }

  /**
   * Marks already-indexed jobs as seen when nothing they're indexed by changed (same content hash and
   * score level); returns the keys that need a full upsert (new or changed jobs).
   */
  touchUnchanged(componentName: string, entries: ReadonlyArray<{ jobKey: string; contentHash: number; level: number; seenMs: number }>): Set<string> {
    const needsUpsert = new Set<string>();
    const componentId = this.componentIds.get(componentName);
    if (componentId === undefined) {
      for (const entry of entries) needsUpsert.add(entry.jobKey);
      return needsUpsert;
    }
    this.write(() => {
      for (const entry of entries) {
        const row = this.statements.touchState.get(entry.jobKey, componentId) as { rid: number; level: number; content_hash: number; seen_ms: number } | undefined;
        if (row && row.content_hash === entry.contentHash && row.level === entry.level) {
          // Seen again: its last-seen time moves only when it's SEEN_REFRESH_MS old (staleness is counted in days), so
          // re-saving a big component (a restart re-saves EURES's ~300k) doesn't rewrite every row.
          if (entry.seenMs - row.seen_ms >= SEEN_REFRESH_MS) this.statements.touchSeen.run(entry.seenMs, row.rid);
        } else {
          needsUpsert.add(entry.jobKey);
        }
      }
    });
    return needsUpsert;
  }

  /** Removes jobs by (component, job key); returns how many were indexed. */
  remove(componentName: string, jobKeys: readonly string[]): number {
    const componentId = this.componentIds.get(componentName);
    if (componentId === undefined) return 0;
    let removed = 0;
    this.write(() => {
      for (const jobKey of jobKeys) {
        const row = this.statements.jobByKey.get(jobKey, componentId) as StoredJobRow | undefined;
        if (row) {
          this.removeRow(row);
          removed += 1;
        }
      }
      this.flushCounters();
    });
    if (removed > 0) this.onFtsWrite?.();
    return removed;
  }

  /** Marks jobs closed (their page is gone) or open again; returns how many rows changed. */
  markClosed(componentName: string, jobKeys: readonly string[], closed: boolean): number {
    const componentId = this.componentIds.get(componentName);
    if (componentId === undefined) return 0;
    let changed = 0;
    this.write(() => {
      for (const jobKey of jobKeys) changed += this.statements.setClosed.run({ closed: closed ? 1 : 0, jobKey, componentId }).changes;
    });
    return changed;
  }

  /** Moves an employer's jobs whose score level changed (an employer's AI scores arrive once). */
  rescoreEmployer(employerKey: string, employerAliasKey: string, levelFor: (employerKey: string) => number): number {
    const rows = this.statements.employerJobs.all({ employerKey, aliasKey: employerAliasKey }) as Array<StoredJobRow & { employer_key: string }>;
    const moves = rows.map((row) => ({ row, level: levelFor(row.employer_key) })).filter((move) => move.level !== move.row.level);
    if (moves.length === 0) return 0;
    const texts = this.searchTexts(moves.map((move) => move.row.haystack));
    this.write(() => {
      moves.forEach(({ row, level }, index) => {
        const rid = this.allocateRid(ridBucketId(row.rid), level);
        this.statements.deleteFts.run(row.rid);
        this.statements.moveJob.run(rid, level, row.rid);
        this.statements.insertFts.run(rid, texts[index]);
      });
      this.flushCounters();
    });
    this.onFtsWrite?.();
    return moves.length;
  }

  /**
   * Moves jobs to the bucket bucketFor gives them now (after the location rules changed), keeping
   * their score level. Rows are re-read here, so jobs re-saved or moved since they were picked are
   * judged on what's stored now; rids no longer in the index are skipped.
   */
  moveToBuckets(rids: readonly number[], bucketFor: (row: BucketedJobRow) => string): number {
    const moves: Array<{ row: BucketedJobRow & StoredJobRow; bucketId: number }> = [];
    for (const rid of rids) {
      const row = this.statements.jobForRebucket.get(rid) as (BucketedJobRow & StoredJobRow) | undefined;
      if (!row) continue;
      const bucketId = this.ensureBucket(bucketFor(row));
      if (bucketId !== row.bucket_id) moves.push({ row, bucketId });
    }
    if (moves.length === 0) return 0;
    const texts = this.searchTexts(moves.map((move) => move.row.haystack));
    this.write(() => {
      moves.forEach(({ row, bucketId }, index) => {
        const rid = this.allocateRid(bucketId, row.level);
        this.statements.deleteFts.run(row.rid);
        this.statements.rebucketJob.run(rid, bucketId, row.rid);
        this.statements.insertFts.run(rid, texts[index]);
      });
      this.flushCounters();
    });
    this.onFtsWrite?.();
    return moves.length;
  }

  /** Does a few pages of FTS b-tree merging; false when no level had enough b-trees to merge. */
  mergeStep(): boolean {
    const before = this.statements.totalChanges.get() as number;
    this.statements.ftsMerge.run();
    // FTS5's documented signal: a merge that did any work changes at least two rows.
    return (this.statements.totalChanges.get() as number) - before >= 2;
  }

  /** Merges FTS segments until nothing is left to merge or maxMs has passed; true when caught up. */
  mergeUntilDone(maxMs: number): boolean {
    const started = Date.now();
    while (Date.now() - started < maxMs) {
      if (!this.mergeStep()) return true;
    }
    return false;
  }

  optimize(): void {
    this.db.exec("INSERT INTO jobs_fts (jobs_fts) VALUES ('optimize')");
  }

  /** Rewrites the file packed: jobs are inserted in score order, not rid order, which leaves pages half full. */
  compact(): void {
    this.db.exec('VACUUM');
  }

  countJobs(): number {
    return Number(this.db.prepare('SELECT count(*) FROM jobs').pluck().get());
  }
}

/** FTS5's answer when an index has too many unmerged segments (not a full disk). */
export function isFtsSegmentLimitError(error: unknown): boolean {
  return (error as { code?: string } | null)?.code === 'SQLITE_FULL';
}
