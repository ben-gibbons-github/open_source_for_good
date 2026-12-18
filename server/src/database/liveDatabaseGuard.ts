/**
 * Check 24, second half (the owner, 2026-10-25; guardrails.md, Batch 3): no test may open the live database. Every database a test
 * can reach is redirected to a temp file by testSetup/databases.setup.ts (CACHE_DB_FILE_FOR_TESTS and friends), and each place that
 * opens one calls refuseLiveDatabase first: under vitest, opening the live file throws instead of writing it. Outside a test it does
 * nothing. Python's tests have the same guard (python/tests/conftest.py).
 */
import path from 'node:path';

/** Whether this process is a vitest run (vitest sets VITEST in every worker). */
export function underTest(env: NodeJS.ProcessEnv = process.env): boolean {
	return Boolean(env.VITEST);
}

/** Throws under a test when `file` is the live database `live`; a no-op otherwise. */
export function refuseLiveDatabase(file: string, live: string, env: NodeJS.ProcessEnv = process.env): void {
	if (!underTest(env)) {
		return;
	}
	if (path.resolve(file) === path.resolve(live)) {
		throw new Error(`[liveDatabaseGuard] a test tried to open the live database ${live}; point it at a temp file (the *_FOR_TESTS variables, testSetup/databases.setup.ts)`);
	}
}
