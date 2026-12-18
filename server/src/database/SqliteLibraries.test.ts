import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// One SQLite library per database file in the server process. The jobs DB (cache/scraped_jobs.sqlite) is opened with
// node:sqlite (connection.ts, ScrapedJobsDb.ts) and the search index (cache/search_index.sqlite) with better-sqlite3
// (SearchIndexStore.ts). Each library carries its own copy of SQLite, and a copy can't see the other's POSIX locks in the
// same process: opening the file, it takes itself for the first connection and truncates the -shm file under the other
// (SIGBUS in the WAL index), and its close() drops the process's locks. That killed the server 8 times on 2026-10-07
// (PriorityPages.ts read the index with node:sqlite).
const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) return sourceFiles(full)
    return entry.name.endsWith('.ts') && !entry.name.endsWith('.test.ts') ? [full] : []
  })
}

/** The first argument of every `new <constructor>(` call in the text. */
function openedWith(text: string, constructor: string): string[] {
  return [...text.matchAll(new RegExp(`new ${constructor}\\(\\s*([^,)]+)`, 'g'))].map((match) => match[1].trim())
}

describe('SQLite libraries', () => {
  const files = sourceFiles(SRC).map((file) => ({ file: path.relative(SRC, file), text: readFileSync(file, 'utf8') }))

  it('opens the search index only with better-sqlite3', () => {
    expect(files.length).toBeGreaterThan(100)
    for (const { file, text } of files) {
      for (const argument of openedWith(text, 'DatabaseSync')) {
        expect(/\bSEARCH_INDEX_FILE\b|search_index\.sqlite|\bindexFile\b/.test(argument), `${file}: new DatabaseSync(${argument})`).toBe(false)
      }
    }
  })

  it('never builds a node:sqlite handle in a file that names the search index (an argument passed through a variable, 2026-10-26)', () => {
    for (const { file, text } of files) {
      if (!/\bSEARCH_INDEX_FILE\b|search_index\.sqlite/.test(text)) continue
      // buildSearchIndex.ts reads the jobs DB as `sourceFile` (SEARCH_INDEX_SOURCE_DB || CACHE_DB_FILE), a separate build process.
      const jobsDbVariables: Record<string, string[]> = { [path.join('searchIndex', 'buildSearchIndex.ts')]: ['sourceFile'] }
      const unnamed = openedWith(text, 'DatabaseSync').filter((argument) => !/SCRAPED_JOBS_DB_FILE|CACHE_DB_FILE|scraped_jobs|':memory:'/i.test(argument)
        && !(jobsDbVariables[file] ?? []).includes(argument))
      expect(unnamed, `${file} names the search index and opens a node:sqlite database not named as the jobs DB`).toEqual([])
    }
  })

  it('opens the jobs DB only with node:sqlite', () => {
    for (const { file, text } of files) {
      if (!/from 'better-sqlite3'/.test(text)) continue
      for (const argument of openedWith(text, 'Database')) {
        expect(/CACHE_DB_FILE|SCRAPED_JOBS_DB_FILE|scraped_jobs/i.test(argument), `${file}: new Database(${argument})`).toBe(false)
      }
    }
  })
})
