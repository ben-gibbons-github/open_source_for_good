/**
 * The dashboard-current assert (the owner, 2026-10-26: "add an assert on dev server load if the progress on scoring isn't updated
 * on scoringDashboard.html"). The page is written by `python3 python/scoring_dashboard.py build` at the repository root; its
 * stamp (a JSON block at the top of the page, id dashboard-stamp) says when it was built and on what. The dev server reads only
 * that block, from the first bytes of the file, and refuses to start unless the stamp:
 *   - has the current pipeline version and weights version (python/pipeline_version.py, exported to pipeline_version.json),
 *   - was generated no more than dashboard_max_age_hours ago (GuardrailThresholds.ts, seed 12),
 *   - covers the newest applied hand answer (its applied time is not later than latestAnswerAtMs),
 *   - counts the live number of stored scorecards.
 * The check is placed just before the agreement check, which stays last (DevGuardrails.ts).
 */
import { existsSync, openSync, readSync, closeSync, statSync } from 'node:fs'
import path from 'node:path'
import type { GuardrailCheck } from './DevGuardrails.js'
import { scorecardConfigDir } from './CompanyScorecard.js'
import { comparableVersion, currentVersions, type CurrentVersions, type VersionsDb } from './ScoringVersions.js'
import { threshold } from './GuardrailThresholds.js'

export const DASHBOARD_FILE_NAME = 'scoringDashboard.html'
export const DASHBOARD_CHECK = 'dashboard current'
export const DASHBOARD_FIX = 'python3 python/scoring_dashboard.py build'
/** The stamp sits in the first bytes of the page; only this much is read. */
const HEAD_BYTES = 16 * 1024
const STAMP_PATTERN = /<script\s+type="application\/json"\s+id="dashboard-stamp">([\s\S]*?)<\/script>/
const MAX_FUTURE_HOURS = 1

export interface DashboardStamp {
  generatedAt: string
  pipelineVersion: string
  weightsVersion: string
  guardrailsFingerprint: string
  latestAnswerAtMs: number
  scorecards: number
}

export interface DashboardFacts {
  nowMs: number
  current: CurrentVersions | null
  latestAnswerAtMs: number
  scorecards: number
  maxAgeHours: number
}

/** The page at the repository root (three levels above prompts/company_ai_v8), or the file a test gives. */
export function dashboardFile(): string {
  return path.resolve(scorecardConfigDir(), '../../..', DASHBOARD_FILE_NAME)
}

/** The stamp block, read from the head of the file only. A missing file, or one without a readable stamp, gives a problem. */
export function readDashboardStamp(file: string): { stamp: DashboardStamp | null; problem?: string } {
  if (!existsSync(file)) return { stamp: null, problem: `${DASHBOARD_FILE_NAME} is missing` }
  let head = ''
  const fd = openSync(file, 'r')
  try {
    const buffer = Buffer.alloc(Math.min(HEAD_BYTES, statSync(file).size))
    readSync(fd, buffer, 0, buffer.length, 0)
    head = buffer.toString('utf8')
  } finally {
    closeSync(fd)
  }
  const match = STAMP_PATTERN.exec(head)
  if (!match) return { stamp: null, problem: `${DASHBOARD_FILE_NAME} has no dashboard-stamp block in its first ${HEAD_BYTES} bytes` }
  try {
    return { stamp: JSON.parse(match[1]) as DashboardStamp }
  } catch {
    return { stamp: null, problem: 'the dashboard-stamp block is not JSON' }
  }
}

/** The newest applied hand answer's time (ai_batch_items, company-ai, hand-* local ids), 0 when there is none. */
export function latestHandAnswerAtMs(db: VersionsDb): number {
  try {
    const row = db.prepare("SELECT MAX(applied_at_ms) AS at FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 AND local_id LIKE 'hand-%'").get() as { at: number | null } | undefined
    return Number(row?.at) || 0
  } catch {
    return 0
  }
}

/** Everything the stamp is compared with that is not in the page itself, as problems (none when the stamp is current). */
export function dashboardProblems(stamp: DashboardStamp, facts: DashboardFacts): string[] {
  const problems: string[] = []
  if (!facts.current) problems.push('the exported versions (pipeline_version.json) are missing: run python3 python/pipeline_version.py export')
  else {
    if (comparableVersion(stamp.pipelineVersion) !== comparableVersion(facts.current.version)) {
      problems.push(`the page is for pipeline ${stamp.pipelineVersion || '(none)'}, the current pipeline is ${facts.current.version}`)
    }
    if (comparableVersion(stamp.weightsVersion) !== comparableVersion(facts.current.weightsVersion)) {
      problems.push(`the page is for weights ${stamp.weightsVersion || '(none)'}, the current weights are ${facts.current.weightsVersion}`)
    }
  }
  const at = Date.parse(stamp.generatedAt)
  if (!Number.isFinite(at)) problems.push(`the page's generatedAt "${stamp.generatedAt}" is not a time`)
  else {
    const ageHours = (facts.nowMs - at) / 3_600_000
    if (ageHours > facts.maxAgeHours) problems.push(`the page was generated ${ageHours.toFixed(1)} hours ago (at most ${facts.maxAgeHours} allowed)`)
    if (ageHours < -MAX_FUTURE_HOURS) problems.push(`the page's generatedAt is ${(-ageHours).toFixed(1)} hours in the future`)
  }
  if (Number(stamp.latestAnswerAtMs) < facts.latestAnswerAtMs) {
    problems.push(`a hand answer was applied at ${new Date(facts.latestAnswerAtMs).toISOString()}, after the page covers (${new Date(Number(stamp.latestAnswerAtMs) || 0).toISOString()})`)
  }
  if (Number(stamp.scorecards) !== facts.scorecards) problems.push(`the page counts ${stamp.scorecards} scorecards, the database holds ${facts.scorecards}`)
  return problems
}

/** The guardrail itself: a file problem, or the stamp's problems against the facts. */
export function dashboardCheckFrom(stamp: DashboardStamp | null, readProblem: string | undefined, facts: DashboardFacts): GuardrailCheck {
  const problems = [...(readProblem ? [readProblem] : []), ...(stamp ? dashboardProblems(stamp, facts) : [])]
  if (problems.length > 0) {
    return {
      name: DASHBOARD_CHECK, ok: false,
      summary: `scoringDashboard.html is not current: ${problems.length} problem${problems.length === 1 ? '' : 's'} (${problems[0]}).`,
      lines: problems,
      fix: DASHBOARD_FIX,
    }
  }
  const ageMinutes = Math.round((facts.nowMs - Date.parse(stamp!.generatedAt)) / 60_000)
  return {
    name: DASHBOARD_CHECK, ok: true,
    summary: `scoringDashboard.html is current: generated ${ageMinutes} minutes ago for pipeline ${stamp!.pipelineVersion}, weights ${stamp!.weightsVersion}, `
      + `${stamp!.scorecards} scorecards, and it covers the newest applied hand answer.`,
    lines: [],
  }
}

/** The check as the guardrail report runs it: the page at `file` (default: the repository's) against the live database. */
export function dashboardGuardrailCheck(db: VersionsDb, scorecards: number, file: string = dashboardFile(), nowMs: number = Date.now()): GuardrailCheck {
  const read = readDashboardStamp(file)
  return dashboardCheckFrom(read.stamp, read.problem, {
    nowMs,
    current: currentVersions(),
    latestAnswerAtMs: latestHandAnswerAtMs(db),
    scorecards,
    maxAgeHours: threshold('dashboard_max_age_hours'),
  })
}
