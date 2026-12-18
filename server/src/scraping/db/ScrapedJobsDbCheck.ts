import { existsSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { Worker } from 'node:worker_threads';
import type { DatabaseSync } from 'node:sqlite';

// The jobs database's corruption check at open (2026-10-17, the server optimizer; the owner approved it: "5: yes").
//
// Since 70b32caef (2026-09-18, with the production cache upload) the first query at open has been a count of every stored
// job, and a "database disk image is malformed" error from it quarantines the files and starts a fresh cache. SQLite
// answers that count from idx_scraped_jobs_component (the smallest b-tree holding every row), so the count reads that
// whole index: 4.2-5.4 s of every start at ~8M jobs, with the event loop blocked.
//
// Now, at open, a probe reads what decides most corrupt files at once: the schema (read by the open itself), the first
// and last entries of that index (its root and both edges), and whether the file is shorter than its page count with no
// write-ahead log to hold the rest (a cut-short copy). The probe only escalates: when it finds anything, the full count
// runs as before and decides, so a file is quarantined exactly when the count fails. The count itself still runs on
// every start, in a worker thread a little after the open (same query, read-only connection, same SQLite library); if
// it fails there, a marker file makes the next open run the count before anything else (and quarantine on failure).
// What changes: corruption only inside that index is quarantined at the next start, not this one.
//
// SCRAPED_JOBS_OPEN_CHECK=full runs the count at every open, as before; =quick skips the background count.

export const FULL_CHECK_SQL = 'SELECT COUNT(*) AS count FROM scraped_jobs';
const BACKGROUND_DELAY_MS = 90_000;

export type OpenCheckMode = 'full' | 'quick' | 'quick+background';

export function openCheckMode(env: NodeJS.ProcessEnv = process.env): OpenCheckMode {
  const value = String(env.SCRAPED_JOBS_OPEN_CHECK ?? '').trim().toLowerCase();
  if (value === 'full') return 'full';
  if (value === 'quick') return 'quick';
  return 'quick+background';
}

export function checkFailedMarker(dbFile: string): string {
  return `${dbFile}.check-failed`;
}

function malformed(detail: string): Error {
  return Object.assign(new Error(`database disk image is malformed (${detail})`), { errcode: 11 });
}

/** The count the open used to run on its own (reads all of idx_scraped_jobs_component). */
export function fullCheck(db: DatabaseSync): void {
  db.prepare(FULL_CHECK_SQL).get();
}

/**
 * Throws a malformed-database error when the cheap reads find something wrong: the first and last entries of the index
 * the full count walks, and the file's length against its page count.
 */
export function quickCheck(db: DatabaseSync, dbFile: string): void {
  db.prepare('SELECT component_name, rowid FROM scraped_jobs INDEXED BY idx_scraped_jobs_component ORDER BY component_name, rowid LIMIT 1').get();
  db.prepare('SELECT component_name, rowid FROM scraped_jobs INDEXED BY idx_scraped_jobs_component ORDER BY component_name DESC, rowid DESC LIMIT 1').get();
  const pageSize = Number((db.prepare('PRAGMA page_size').get() as { page_size: number }).page_size);
  const pageCount = Number((db.prepare('PRAGMA page_count').get() as { page_count: number }).page_count);
  let fileBytes = 0;
  let walBytes = 0;
  try {
    fileBytes = statSync(dbFile).size;
  } catch {
    return; // an in-memory or missing file: nothing to compare
  }
  try {
    walBytes = statSync(`${dbFile}-wal`).size;
  } catch {
    walBytes = 0;
  }
  // The log's 32-byte header holds no pages; with frames in it, pages past the file's end can be there.
  if (walBytes <= 32 && pageCount * pageSize > fileBytes) {
    throw malformed(`${fileBytes} bytes on disk, ${pageCount} pages of ${pageSize} expected`);
  }
}

/**
 * The open's check: throws what the full count throws when the file is corrupt (the caller quarantines it on a malformed
 * error); otherwise returns whether the count still needs to run in the background.
 */
export function checkAtOpen(db: DatabaseSync, dbFile: string, mode: OpenCheckMode = openCheckMode()): { backgroundCheck: boolean } {
  const marker = checkFailedMarker(dbFile);
  if (mode === 'full' || existsSync(marker)) {
    const flagged = existsSync(marker);
    fullCheck(db);
    if (flagged) {
      rmSync(marker, { force: true });
      console.warn('[ScrapedJobsDb] The last background check failed, but the full check at this open passed: kept the database.');
    }
    return { backgroundCheck: false };
  }
  try {
    quickCheck(db, dbFile);
  } catch (error) {
    console.warn(`[ScrapedJobsDb] Quick check at open failed (${String((error as Error)?.message ?? error)}); running the full check.`);
    fullCheck(db);
    return { backgroundCheck: false };
  }
  return { backgroundCheck: mode === 'quick+background' };
}

// The worker opens its own read-only connection (node:sqlite, the library this process already uses for this file:
// one SQLite library per file per process, SqliteLibraries.test.ts) and runs the same count.
const WORKER_SOURCE = `
const { parentPort, workerData } = require('node:worker_threads');
const { DatabaseSync } = require('node:sqlite');
let db;
try {
  db = new DatabaseSync(workerData.file, { readOnly: true });
  db.exec('PRAGMA busy_timeout = 5000;');
  const started = Date.now();
  const row = db.prepare(workerData.sql).get();
  parentPort.postMessage({ ok: true, count: Number(row.count), ms: Date.now() - started });
} catch (error) {
  parentPort.postMessage({ ok: false, message: String(error && error.message || error), errcode: error && error.errcode });
} finally {
  try { db && db.close(); } catch {}
}
`;

export interface BackgroundCheckResult {
  ok: boolean;
  malformed: boolean;
  count?: number;
  ms?: number;
  message?: string;
}

function isMalformed(message: string, errcode: unknown): boolean {
  const text = message.toLowerCase();
  return errcode === 11 || text.includes('malformed') || text.includes('database disk image');
}

/** Runs the full count in a worker thread; on a malformed error, writes the marker the next open acts on. */
export function runBackgroundFullCheck(dbFile: string): Promise<BackgroundCheckResult> {
  return new Promise((resolve) => {
    let worker: Worker;
    try {
      worker = new Worker(WORKER_SOURCE, { eval: true, workerData: { file: dbFile, sql: FULL_CHECK_SQL } });
    } catch (error) {
      resolve({ ok: false, malformed: false, message: String(error) });
      return;
    }
    worker.unref();
    let settled = false;
    const finish = (result: BackgroundCheckResult) => {
      if (settled) return;
      settled = true;
      if (result.malformed) {
        try {
          writeFileSync(checkFailedMarker(dbFile), `${new Date().toISOString()} ${result.message ?? ''}\n`);
        } catch {
          // The error is logged below either way.
        }
        console.error(`[ScrapedJobsDb] Background check found the database malformed (${result.message}); the next start runs the full check and quarantines it if it fails again.`);
      } else if (!result.ok) {
        console.warn(`[ScrapedJobsDb] Background check did not finish: ${result.message}`);
      }
      resolve(result);
    };
    worker.once('message', (message: { ok: boolean; count?: number; ms?: number; message?: string; errcode?: unknown }) => {
      finish(message.ok
        ? { ok: true, malformed: false, count: message.count, ms: message.ms }
        : { ok: false, malformed: isMalformed(String(message.message ?? ''), message.errcode), message: message.message });
    });
    worker.once('error', (error) => finish({ ok: false, malformed: false, message: String(error) }));
    worker.once('exit', (code) => finish({ ok: false, malformed: false, message: `worker exited with code ${code}` }));
  });
}

/** Starts the background count a little after the open, off the start-up's busiest stretch. */
export function scheduleBackgroundFullCheck(dbFile: string, delayMs = BACKGROUND_DELAY_MS): void {
  const timer = setTimeout(() => {
    void runBackgroundFullCheck(dbFile).then((result) => {
      if (result.ok) console.log(`[ScrapedJobsDb] Background check passed: ${result.count} rows counted in ${result.ms}ms.`);
    });
  }, delayMs);
  timer.unref();
}
