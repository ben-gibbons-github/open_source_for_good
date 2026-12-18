import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { CACHE_DB_FILE } from './connection.js';
import { refuseLiveDatabase, underTest } from './liveDatabaseGuard.js';
import { SEARCH_INDEX_FILE, LIVE_SEARCH_INDEX_FILE } from '../searchIndex/searchIndexPaths.js';
import { REPORTS_FILE } from '../reports/ReportStore.js';

// Check 24, second half (guardrails.md, Batch 3): no test opens the live database.
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const LIVE_JOBS_DB = path.resolve(moduleDir, '../../cache/scraped_jobs.sqlite');

describe('the live database guard (check 24)', () => {
	it('throws when a test opens the live jobs database', () => {
		expect(underTest()).toBe(true);
		expect(() => refuseLiveDatabase(LIVE_JOBS_DB, LIVE_JOBS_DB)).toThrow(/tried to open the live database/);
		expect(() => refuseLiveDatabase(path.join(path.dirname(LIVE_JOBS_DB), '.', 'scraped_jobs.sqlite'), LIVE_JOBS_DB)).toThrow();
	});

	it('lets a temp file through', () => {
		expect(() => refuseLiveDatabase(path.join(process.env.TMPDIR ?? '/tmp', 'not-live.sqlite'), LIVE_JOBS_DB)).not.toThrow();
	});

	it('does nothing outside a test (the server and its scripts)', () => {
		expect(() => refuseLiveDatabase(LIVE_JOBS_DB, LIVE_JOBS_DB, {})).not.toThrow();
	});

	it('gives every database a test reaches a temp path, never the live file', () => {
		expect(CACHE_DB_FILE).not.toBe(LIVE_JOBS_DB);
		expect(SEARCH_INDEX_FILE).not.toBe(LIVE_SEARCH_INDEX_FILE);
		expect(REPORTS_FILE).not.toBe(path.resolve(moduleDir, '../../cache/reports.sqlite'));
	});
});
