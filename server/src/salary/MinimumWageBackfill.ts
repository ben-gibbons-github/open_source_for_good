import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { CACHE_DB_FILE, getCacheDb } from '../database/connection.js'
import scrapedEmployerCache from '../scraping/core/ScrapedEmployerCache.js'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { buildIndexedJobDocument, jobContentHash, prepareIndexedJob, type IndexedJobDocument } from '../searchIndex/jobDocument.js'
import { SEARCH_INDEX_FILE } from '../searchIndex/searchIndexPaths.js'
import { hidesForMinimumWage, implausiblePay } from './MinimumWage.js'

// Once per version of the pay rule (MinimumWage.ts hidesForMinimumWage): indexes again the stored jobs it hides, as saving
// them would. Their documents carry the mark (FLAG_BELOW_MINIMUM_PAY) and their content hash counts it, so a job whose
// mark should change is indexed again when it's next saved; jobs indexed since the rule are marked as they're indexed.
// Bump RULE_VERSION when the rule changes, so that jobs not saved again are judged by the new rule (clearing the marks it
// no longer gives first: none to clear in version 1). Walks the jobs DB a page of rows at a time, reading only the pay and
// place of jobs with posted pay (and the whole posting of the few whose figure is implausible), yielding between pages.

const RULE_VERSION = 1
const PAGE = 1_000
const MARKER_DIR = path.join(path.dirname(CACHE_DB_FILE), 'source-purge')

interface PayRow {
  rowid: number
  component_name: string
  job_key: string
  salary_min: number | null
  salary_max: number | null
  salary_period: string | null
  salary_currency: string | null
  location: string | null
}

/** Indexes again, once, the stored jobs hidden for their pay; returns how many index rows it changed. */
export async function backfillBelowMinimumPay(): Promise<number> {
  const marker = path.join(MARKER_DIR, `below-minimum-pay-v${RULE_VERSION}.done`)
  if (existsSync(marker) || !existsSync(SEARCH_INDEX_FILE)) return 0
  const { getSearchIndex } = await import('../searchIndex/searchIndexRuntime.js')
  const store = getSearchIndex()?.store
  if (!store) return 0
  const db = getCacheDb()
  const pageEnd = db.prepare('SELECT max(rowid) AS last FROM (SELECT rowid FROM scraped_jobs WHERE rowid > ? ORDER BY rowid LIMIT ?)')
  const postedPay = db.prepare(`SELECT rowid, component_name, job_key,
      json_extract(payload_json, '$.salary_min') AS salary_min, json_extract(payload_json, '$.salary_max') AS salary_max,
      json_extract(payload_json, '$.salary_period') AS salary_period, json_extract(payload_json, '$.salary_currency') AS salary_currency,
      json_extract(payload_json, '$.location') AS location
    FROM scraped_jobs WHERE rowid > ? AND rowid <= ? AND instr(payload_json, '"salary_source"') > 0
      AND json_extract(payload_json, '$.salary_source') = 'posted'`)
  const posting = db.prepare('SELECT payload_json FROM scraped_jobs WHERE rowid = ?')
  const indexed = store.db.prepare('SELECT seen_ms FROM jobs WHERE job_key = ? AND component_id = ?')
  let checked = 0
  let changed = 0
  for (let after = 0; ;) {
    const last = (pageEnd.get(after, PAGE) as { last: number | null } | undefined)?.last
    if (last === null || last === undefined) break
    const byComponent = new Map<string, Array<{ doc: IndexedJobDocument; seenMs: number }>>()
    for (const row of postedPay.all(after, last) as unknown as PayRow[]) {
      checked += 1
      // The figure first; the whole posting only when the figure is implausible.
      if (!implausiblePay(row as unknown as ScrapedJob)) continue
      let raw: ScrapedJob
      try {
        raw = JSON.parse((posting.get(row.rowid) as { payload_json: string } | undefined)?.payload_json ?? '') as ScrapedJob
      } catch {
        continue
      }
      const job = prepareIndexedJob(row.component_name, raw)
      const componentId = store.componentIdOf(row.component_name)
      // Only jobs the index holds (not a blocked source's, nor one indexing hasn't reached), keeping their last-seen time.
      const seen = componentId === undefined ? undefined : indexed.get(row.job_key, componentId) as { seen_ms: number } | undefined
      if (!seen || !hidesForMinimumWage(job)) continue
      const company = String(job.company_name ?? '').trim()
      const employer = company ? scrapedEmployerCache.getEmployerScoresByName(company) : null
      const doc = buildIndexedJobDocument(row.component_name, job, row.job_key, employer, jobContentHash(raw))
      byComponent.set(row.component_name, [...(byComponent.get(row.component_name) ?? []), { doc, seenMs: seen.seen_ms }])
    }
    for (const [componentName, entries] of byComponent) {
      const result = store.upsert(componentName, entries)
      changed += result.updated + result.moved
    }
    after = last
    await new Promise<void>((resolve) => setImmediate(resolve))
  }
  mkdirSync(MARKER_DIR, { recursive: true })
  writeFileSync(marker, `${new Date().toISOString()} indexed ${changed} hidden job(s) again, of ${checked} with posted pay\n`)
  console.log(`[MinimumWage] Hid ${changed} full-time job(s) whose posted pay is far below their country's minimum wage (of ${checked} with posted pay).`)
  return changed
}
