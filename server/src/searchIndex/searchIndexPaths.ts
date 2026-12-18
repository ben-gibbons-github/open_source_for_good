import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Kept free of heavy imports so the jobs DB can check for an index without loading one.
const moduleDir = path.dirname(fileURLToPath(import.meta.url));

/** The search index file, next to the jobs DB (SEARCH_INDEX_FILE overrides it). */
/** The live index's own path (never a test's: database/liveDatabaseGuard.ts). */
export const LIVE_SEARCH_INDEX_FILE = path.resolve(moduleDir, '../../cache/search_index.sqlite');
export const SEARCH_INDEX_FILE = process.env.SEARCH_INDEX_FILE || LIVE_SEARCH_INDEX_FILE;
