/**
 * The sentinel (the owner, 2026-10-27: the safeguards for the scoring and review agents; guardrails.md, "Sentinel"). The Python
 * sentinel (python/sentinel.py check) evaluates the invariants and writes server/cache/sentinel.json; this guardrail reads that file.
 *
 *   sentinel   the file exists and parses; no critical alert is listed in it (receipts after the cutover, forbidden-path commits,
 *              spend past the budget); and it is not older than sentinel_max_age_hours while agents ran (the file's agents_recent).
 *
 * Read only. A missing file fails with the command that writes it: the sentinel has never run here.
 */
import fs from 'node:fs'

/** The check's shape (DevGuardrails.GuardrailCheck), restated so this module does not import the guardrails. */
export interface SentinelGuardCheck {
  name: string
  ok: boolean
  summary: string
  lines: string[]
  fix?: string
}

export const SENTINEL_CHECK_NAME = 'sentinel'
export const SENTINEL_FIX = 'python3 python/sentinel.py check (from a Claude session), then python3 python/sentinel.py status: a critical alert needs the coordinator (the stop flag is set until it is resolved)'

/** The fields of sentinel.json this check reads (python/sentinel.py, write_json). */
export interface SentinelFile {
  time?: string
  time_ms?: number
  agents_recent?: boolean
  critical?: string[]
  alerts?: string[]
  stopped?: boolean
  checks?: Array<{ name: string; severity: string; ok: boolean; detail: string }>
}

/** The sentinel's check, over the file's text (or null when there is no file). `nowMs` and `maxAgeMs` are passed in for the tests. */
export function sentinelCheckFrom(text: string | null, nowMs: number, maxAgeMs: number, file = 'cache/sentinel.json'): SentinelGuardCheck {
  const fail = (summary: string, lines: string[] = []): SentinelGuardCheck =>
    ({ name: SENTINEL_CHECK_NAME, ok: false, summary, lines, fix: SENTINEL_FIX })
  if (text === null) {
    return fail(`${file} is missing: the sentinel has not run here.`)
  }
  let data: SentinelFile
  try {
    data = JSON.parse(text) as SentinelFile
  } catch (error) {
    return fail(`${file} does not parse: ${(error as Error).message}.`)
  }
  const critical = data.critical ?? []
  if (critical.length > 0) {
    const detail = (data.checks ?? []).filter((c) => critical.includes(c.name) && !c.ok).map((c) => `${c.name}: ${c.detail}`)
    return fail(`the sentinel's last run (${data.time ?? 'no time'}) has ${critical.length} critical alert(s): ${critical.join(', ')}.`, detail.slice(0, 20))
  }
  const time = typeof data.time_ms === 'number' ? data.time_ms : NaN
  if (!Number.isFinite(time)) {
    return fail(`${file} has no time: the sentinel must run again.`)
  }
  const ageMs = nowMs - time
  if (ageMs > maxAgeMs && data.agents_recent === true) {
    return fail(`the sentinel last ran ${Math.round(ageMs / 60000)} minutes ago, while agents were running: it is stale (older than ${Math.round(maxAgeMs / 60000)} minutes).`)
  }
  const alerts = data.alerts ?? []
  return {
    name: SENTINEL_CHECK_NAME,
    ok: true,
    summary: `the sentinel ran ${data.time ?? '(no time)'}: no critical alert${alerts.length > 0 ? `; ${alerts.length} alert(s): ${alerts.join(', ')}` : ''}.`,
    lines: alerts.length > 0 ? (data.checks ?? []).filter((c) => !c.ok).map((c) => `${c.name}: ${c.detail}`).slice(0, 20) : [],
  }
}

/** The check against the file on disk (fileText reads it; a missing file is null). */
export function sentinelCheck(file: string, nowMs: number, maxAgeMs: number): SentinelGuardCheck {
  let text: string | null = null
  try {
    text = fs.readFileSync(file, 'utf8')
  } catch {
    text = null
  }
  return sentinelCheckFrom(text, nowMs, maxAgeMs, file)
}
