/**
 * The dashboard-current assert (ScoringDashboard.ts; the owner, 2026-10-26). Pure functions and temp files only: no database.
 */
import { describe, it, expect } from 'vitest'
import { mkdtempSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { DASHBOARD_CHECK, DASHBOARD_FIX, dashboardCheckFrom, dashboardProblems, readDashboardStamp, type DashboardFacts, type DashboardStamp } from './ScoringDashboard.js'

const NOW = Date.parse('2026-10-26T12:00:00Z')
const CURRENT = { version: '9.126.0', weightsVersion: '3.4.0' }
const ANSWER_MS = Date.parse('2026-10-26T10:00:00Z')

const stamp = (over: Partial<DashboardStamp> = {}): DashboardStamp => ({
  generatedAt: '2026-10-26T11:00:00Z',
  pipelineVersion: '9.126.0',
  weightsVersion: '3.4.0',
  guardrailsFingerprint: 'abc',
  latestAnswerAtMs: ANSWER_MS,
  scorecards: 11,
  ...over,
})

const facts = (over: Partial<DashboardFacts> = {}): DashboardFacts => ({
  nowMs: NOW,
  current: CURRENT,
  latestAnswerAtMs: ANSWER_MS,
  scorecards: 11,
  maxAgeHours: 12,
  ...over,
})

/** A page whose stamp block sits at its top, as the generator writes it, then a large body. */
const page = (s: DashboardStamp | null, body = 'x'.repeat(100)): string =>
  `<!doctype html><html><head>${s ? `<script type="application/json" id="dashboard-stamp">${JSON.stringify(s)}</script>` : ''}</head><body>${body}</body></html>`

const writeTemp = (text: string): string => {
  const file = path.join(mkdtempSync(path.join(os.tmpdir(), 'dashboard-')), 'scoringDashboard.html')
  writeFileSync(file, text)
  return file
}

describe('dashboard current (ScoringDashboard.ts)', () => {
  it('passes on a fresh stamp for the current versions, the newest answer and the live count', () => {
    const check = dashboardCheckFrom(stamp(), undefined, facts())
    expect(check.name).toBe(DASHBOARD_CHECK)
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('is current')
    expect(dashboardProblems(stamp(), facts())).toEqual([])
  })

  it('fails on a stale generatedAt (older than dashboard_max_age_hours)', () => {
    const check = dashboardCheckFrom(stamp({ generatedAt: '2026-10-25T23:00:00Z' }), undefined, facts())
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toContain('hours ago')
    expect(check.fix).toBe(DASHBOARD_FIX)
    expect(DASHBOARD_FIX).toBe('python3 python/scoring_dashboard.py build')
  })

  it('fails on an old pipeline version', () => {
    const check = dashboardCheckFrom(stamp({ pipelineVersion: '9.125.0' }), undefined, facts())
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toContain('current pipeline is 9.126.0')
  })

  it('fails on old weights', () => {
    const check = dashboardCheckFrom(stamp({ weightsVersion: '3.3.0' }), undefined, facts())
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toContain('current weights are 3.4.0')
  })

  it('fails when a hand answer was applied after the page was built', () => {
    const later = dashboardCheckFrom(stamp(), undefined, facts({ latestAnswerAtMs: ANSWER_MS + 60_000 }))
    expect(later.ok).toBe(false)
    expect(later.lines.join(' ')).toContain('applied at')
  })

  it('fails when the scorecard count differs from the live count', () => {
    const check = dashboardCheckFrom(stamp({ scorecards: 10 }), undefined, facts({ scorecards: 11 }))
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toContain('counts 10 scorecards, the database holds 11')
  })

  it('fails when the page is missing', () => {
    const read = readDashboardStamp(path.join(os.tmpdir(), 'no-such-dashboard-file', 'scoringDashboard.html'))
    expect(read.stamp).toBeNull()
    const check = dashboardCheckFrom(read.stamp, read.problem, facts())
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('missing')
  })

  it('fails when the page has no stamp block, and reads the stamp from the head of the file only', () => {
    expect(dashboardCheckFrom(...withRead(writeTemp(page(null)))).ok).toBe(false)
    // A stamp placed after the first 16 KB is not read: the page must carry its stamp at its top.
    const late = `<!doctype html><html><head></head><body>${'y'.repeat(20_000)}<script type="application/json" id="dashboard-stamp">${JSON.stringify(stamp())}</script></body></html>`
    expect(dashboardCheckFrom(...withRead(writeTemp(late))).ok).toBe(false)
  })

  it('passes end to end on a written page with a fresh stamp', () => {
    const file = writeTemp(page(stamp()))
    const read = readDashboardStamp(file)
    expect(read.stamp?.pipelineVersion).toBe('9.126.0')
    expect(dashboardCheckFrom(read.stamp, read.problem, facts()).ok).toBe(true)
  })
})

/** The read of a file, as the arguments dashboardCheckFrom takes (checked against the current facts). */
function withRead(file: string): [DashboardStamp | null, string | undefined, DashboardFacts] {
  const read = readDashboardStamp(file)
  return [read.stamp, read.problem, facts()]
}
