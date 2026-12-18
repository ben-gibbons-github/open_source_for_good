/**
 * Vitest setup (server/vitest.config.ts): every database a test can open is a temp file of its own, per test worker, so no test
 * writes the live database (check 24; database/liveDatabaseGuard.ts refuses the live file as the backstop). The directory is
 * removed when the worker exits.
 */
import { mkdtempSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const dir = mkdtempSync(path.join(os.tmpdir(), 'jfs-test-db-'));
process.env.CACHE_DB_FILE_FOR_TESTS = path.join(dir, 'scraped_jobs.sqlite');
process.env.SCRAPED_JOBS_DB_FILE_FOR_TESTS = path.join(dir, 'scraped_jobs.sqlite');
process.env.SEARCH_INDEX_FILE = path.join(dir, 'search_index.sqlite');
process.env.REPORTS_DB_FILE = path.join(dir, 'reports.sqlite');
process.on('exit', () => rmSync(dir, { recursive: true, force: true }));
