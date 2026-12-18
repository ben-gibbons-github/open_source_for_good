import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Scrape passes repeat while the server runs (2026-10-07). A pass reads only the sources whose stored jobs are older
// than their refresh interval (a day for most) or whose last run stopped part way (cachesNeedUpdating.json: CareerPlug's
// backlog, EURES' Germany). Until then a pass ran only at startup and sources were refreshed only by restarts, which also
// killed the long runs in flight.
// 2026-10-17 (the owner: "the server should only re-read new jobs in every 24 hours at most"): a pass starts at most once
// every SCRAPE_PASS_MIN_INTERVAL_HOURS (default 24), counted from the last pass's start and kept across restarts
// (cache/last-scrape-pass.json): a restart within that time scrapes nothing until it's up.

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const LAST_PASS_FILE = path.resolve(moduleDir, '../../../cache/last-scrape-pass.json')

/** Hours between the starts of two scrape passes (SCRAPE_PASS_MIN_INTERVAL_HOURS, default 24; 0 stops repeating). */
export function scrapePassIntervalMs(env: NodeJS.ProcessEnv = process.env): number {
  const hours = Number(env.SCRAPE_PASS_MIN_INTERVAL_HOURS ?? 24)
  return Number.isFinite(hours) && hours > 0 ? hours * 3_600_000 : 0
}

/** Kept for the old setting's name: minutes between passes, now the interval above unless SCRAPE_PASS_PAUSE_MINUTES is set. */
export function scrapePassPauseMs(env: NodeJS.ProcessEnv = process.env): number {
  if (env.SCRAPE_PASS_PAUSE_MINUTES === undefined) return scrapePassIntervalMs(env)
  const minutes = Number(env.SCRAPE_PASS_PAUSE_MINUTES)
  return Number.isFinite(minutes) && minutes > 0 ? minutes * 60_000 : 0
}

export function lastScrapePassStartMs(file = LAST_PASS_FILE): number | null {
  try {
    const value = Number((JSON.parse(readFileSync(file, 'utf8')) as { startedAt?: number }).startedAt)
    return Number.isFinite(value) && value > 0 ? value : null
  } catch {
    return null
  }
}

export function recordScrapePassStart(nowMs = Date.now(), file = LAST_PASS_FILE): void {
  try {
    if (!existsSync(path.dirname(file))) mkdirSync(path.dirname(file), { recursive: true })
    writeFileSync(file, JSON.stringify({ startedAt: nowMs, at: new Date(nowMs).toISOString() }))
  } catch {
    // Unwritable cache folder: the next start scrapes again.
  }
}

/** How long until the next pass may start: 0 when none ran within the interval. */
export function msUntilNextScrapePass(intervalMs: number, nowMs = Date.now(), lastMs = lastScrapePassStartMs()): number {
  if (!lastMs || intervalMs <= 0) return 0
  return Math.max(0, lastMs + intervalMs - nowMs)
}

/** Runs `runPass` again `pauseMs` after each pass ends, `passes` times (forever by default); a failed pass is logged. */
export async function repeatScrapePasses(runPass: () => Promise<void>, pauseMs: number, passes = Number.POSITIVE_INFINITY): Promise<void> {
  for (let pass = 0; pass < passes && pauseMs > 0; pass += 1) {
    await new Promise((resolve) => setTimeout(resolve, pauseMs))
    try {
      await runPass()
    } catch (error) {
      console.error('[Scraper] A repeated scrape pass failed:', error)
    }
  }
}
