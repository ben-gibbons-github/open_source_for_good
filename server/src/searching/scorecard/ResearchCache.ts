import { createHash } from 'node:crypto'
import { getCacheDb } from '../../database/connection.js'

// What live prompt-8.0 research fetched (paid web searches, public records), kept in the cache database so asking
// about an employer again (a re-roll, a later refresh) neither pays nor waits for them twice. A row older than the
// lifetime its caller gives is fetched again.

let tableReady = false

function ensureTable(): void {
  if (tableReady) return
  getCacheDb().exec(`CREATE TABLE IF NOT EXISTS employer_research_cache (
    key TEXT PRIMARY KEY, kind TEXT NOT NULL, value TEXT NOT NULL, saved_at_ms INTEGER NOT NULL
  )`)
  tableReady = true
}

function keyFor(parts: unknown[]): string {
  return createHash('sha256').update(JSON.stringify(parts)).digest('hex').slice(0, 24)
}

/** The cached value for these key parts (their first is the kind: 'search', 'sec-submissions', ...), else fetched and saved. */
export async function cachedResearch<T>(parts: [string, ...unknown[]], maxAgeMs: number, fetch: () => Promise<T>): Promise<{ value: T; cached: boolean }> {
  ensureTable()
  const key = keyFor(parts)
  const row = getCacheDb().prepare('SELECT value, saved_at_ms FROM employer_research_cache WHERE key = ?').get(key) as
    { value?: string; saved_at_ms?: number } | undefined
  if (row?.value !== undefined && Date.now() - Number(row.saved_at_ms ?? 0) < maxAgeMs) {
    return { value: JSON.parse(row.value) as T, cached: true }
  }
  const value = await fetch()
  getCacheDb()
    .prepare('INSERT OR REPLACE INTO employer_research_cache (key, kind, value, saved_at_ms) VALUES (?, ?, ?, ?)')
    .run(key, parts[0], JSON.stringify(value ?? null), Date.now())
  return { value, cached: false }
}
