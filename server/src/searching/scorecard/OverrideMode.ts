import { readFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { scorecardGeneration } from './EmployerScorecardStore.js'
import { comparableVersion, currentVersions, ensureVersionColumns, PIPELINE_COLUMN, type VersionsDb } from './ScoringVersions.js'

/**
 * Override mode (the owner, 2026-10-29: "add a `npm run override` command which starts the server anyways"): `npm run override`
 * sets OVERRIDE_MODE=1. The dev-start checks that would stop the server (ScoringVersions, DevGuardrails) print their full
 * reports as warnings and record what failed here instead of exiting; the client shows a red banner listing it
 * (GET /api/dev/override, OverrideBanner.tsx); and only employers whose stored scorecard is on the current pipeline version
 * are shown, every other employer hidden from search the way a red flag hides one on the live site (RedFlagHiding.ts).
 * Never on the live site: NODE_ENV=production ignores the switch.
 */

export interface OverrideFailure {
  /** The check that failed: ScoringVersions, Guardrails, ... */
  source: string
  /** The stage it ran at ("at start", "after the re-score"). */
  stage: string
  /** One line for the banner. */
  summary: string
  /** The full report, as the console got it. */
  lines: string[]
}

export function isOverrideMode(): boolean {
  return process.env.OVERRIDE_MODE === '1' && process.env.NODE_ENV !== 'production'
}

/**
 * Warn, don't stop (the owner, 2026-11-03: "change all of the server locks to warnings ... the server still starts, but it yells
 * at you"): every dev-start check that used to exit the process (ScoringVersions, DevGuardrails) now prints its report and
 * records it for the red banner, in every dev run. STRICT_START=1 brings the old stop back. Unlike override mode this does NOT
 * hide the employers that are not on the current pipeline version from search. Never on the live site (it never stops here).
 */
export function warnInsteadOfStopping(): boolean {
  return process.env.NODE_ENV !== 'production' && process.env.STRICT_START !== '1'
}

const failures = new Map<string, OverrideFailure>()

/** A failed check in override mode: kept for the banner (one entry per source and stage, the latest wins) and printed as a warning. */
export function recordOverrideFailure(failure: OverrideFailure): void {
  failures.set(`${failure.source}|${failure.stage}`, failure)
  const bar = '!'.repeat(100)
  console.warn(`\n${bar}\n[Override] ${failure.source} ${failure.stage}: FAILING, the server keeps running (npm run override).\n`
    + `[Override] ${failure.summary}\n${failure.lines.join('\n')}\n${bar}\n`)
}

/** A check that passes in override mode: its earlier failure at the same stage is gone from the banner. */
export function clearOverrideFailure(source: string, stage: string): void {
  failures.delete(`${source}|${stage}`)
}

/** The last `npm run green` run (green/green.check.ts), as banner failures. Stale when the file is older than the pipeline's latest answer: its date is shown. */
function lastGreenFailures(): OverrideFailure[] {
  try {
    const raw = JSON.parse(readFileSync(path.resolve(process.cwd(), 'cache', 'green_report.json'), 'utf8')) as {
      generatedAt?: string; totalChecks?: number; failures?: Array<{ source: string; name: string; summary: string; lines: string[]; fix?: string }>
    }
    const when = raw.generatedAt ?? 'unknown time'
    return (raw.failures ?? []).map((f) => ({
      source: f.source, stage: `npm run green at ${when}`, summary: `${f.name}: ${f.summary}`,
      lines: [...f.lines, ...(f.fix ? [`to fix: ${f.fix}`] : [])],
    }))
  } catch {
    return []
  }
}

export function overrideStatus(): { active: boolean; warnOnly: boolean; pipelineVersion: string | null; shownEmployers: number; failures: OverrideFailure[] } {
  return {
    active: isOverrideMode(),
    warnOnly: warnInsteadOfStopping(),
    pipelineVersion: currentVersions()?.version ?? null,
    shownEmployers: isOverrideMode() ? latestPipelineKeys().size : 0,
    failures: [...failures.values(), ...lastGreenFailures()],
  }
}

/** For tests. */
export function resetOverrideForTesting(): void {
  failures.clear()
  latest = null
  latestAt = -1
}

// The employers scored by the current pipeline: their keys, read again whenever a scorecard is saved or cleared.
let latest: Set<string> | null = null
let latestAt = -1

function latestPipelineKeys(): Set<string> {
  const generation = scorecardGeneration()
  if (latest && latestAt === generation) return latest
  const version = currentVersions()?.version
  const keys = new Set<string>()
  if (version) {
    const db = getCacheDb() as unknown as VersionsDb
    ensureVersionColumns(db)
    const current = comparableVersion(version)
    const rows = db.prepare(`SELECT employer_key AS key, ${PIPELINE_COLUMN} AS pipeline FROM scraped_employer_cache WHERE scorecard_json != ''`)
      .all() as Array<{ key: string; pipeline: string | null }>
    for (const row of rows) if (String(row.pipeline ?? '') === current) keys.add(String(row.key).trim().toLowerCase())
  }
  latest = keys
  latestAt = generation
  return keys
}

/** In override mode, whether search leaves this employer out: it has no scorecard on the current pipeline version. */
export function isHiddenByOverride(employerName: unknown): boolean {
  if (!isOverrideMode()) return false
  const key = String(employerName ?? '').trim().toLowerCase()
  return !key || !latestPipelineKeys().has(key)
}
