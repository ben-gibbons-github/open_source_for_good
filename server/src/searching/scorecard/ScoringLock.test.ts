import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { explainScorecard, loadScorecardConfig, SCORE_NAMES, scoreScorecard, scorecardMatrix, type ScorecardAnswers, type ScoreName } from './CompanyScorecard.js'
import { breathe } from './scoringLockTray.js'

// Holds the scores to scoring_lock.json (scoringLockCli.ts): every stored employer's scores and generated edge cases'
// as they were when it was built, and checks that what the UI shows (the breakdown and the scorecard tray) gives exactly
// those scores. A change to how scores are shown must pass this unchanged; rebuild the lock only when scores are meant
// to change.

type Change = [owner: string, key: string, value: unknown]
interface LockedCase {
  name: string
  changes: Change[]
  expected: { audit: number; impact: number; qualityOfLife: number; auditLimited: boolean; qualityOfLifeLimited: boolean; penalties: string[]; auditPenaltyShare: number }
}
const lock = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'scoring_lock.json'), 'utf8')) as {
  scorecardVersion: string
  reference: ScorecardAnswers
  optionPoints: Record<ScoreName, Record<string, Record<string, number>>>
  employers: LockedCase[]
  generated: LockedCase[]
}

function answersOf(testCase: LockedCase): ScorecardAnswers {
  const out: ScorecardAnswers = JSON.parse(JSON.stringify(lock.reference))
  for (const [owner, key, value] of testCase.changes) {
    if (owner === 'tags') out.tags = value
    else out[owner] = { ...(out[owner] ?? {}), [key]: value }
  }
  return out
}

const EXACT = 1e-9

describe('Scoring lock', () => {
  const config = loadScorecardConfig()
  const cases = [...lock.employers, ...lock.generated]

  it('covers the stored employers and the generated edge cases', () => {
    expect(lock.scorecardVersion).toBe(config.scorecardVersion)
    // Stored employers whose answers this scoring reads: none just after a scorecard that can't read the last one's answers
    // (v11, 2026-10-07) until employers are asked again and the lock is rebuilt (npm run scorecard:lock); 400+ under v10.
    expect(lock.employers.length).toBeGreaterThanOrEqual(config.scorecardVersion === 'v11' ? 0 : 400)
    expect(lock.generated.length).toBeGreaterThan(500)
    // Every red flag fires somewhere, the floor holds somewhere, and some scores are limited information.
    const flagged = new Set(cases.flatMap((c) => c.expected.penalties))
    expect(config.penalties.every((penalty) => flagged.has(penalty.label))).toBe(true)
    expect(cases.some((c) => c.expected.auditLimited) && cases.some((c) => c.expected.qualityOfLifeLimited)).toBe(true)
  })

  it('gives every locked case exactly its locked scores', async () => {
    for (const [i, testCase] of cases.entries()) {
      if (i % 200 === 0) await breathe()
      const scores = scoreScorecard(config, answersOf(testCase))
      const want = testCase.expected
      for (const score of SCORE_NAMES) expect(Math.abs(scores[score] - want[score]), `${testCase.name} ${score}`).toBeLessThan(EXACT)
      expect(scores.auditLimited, testCase.name).toBe(want.auditLimited)
      expect(scores.qualityOfLifeLimited, testCase.name).toBe(want.qualityOfLifeLimited)
      expect(scores.penalties, testCase.name).toEqual(want.penalties)
      expect(scores.auditPenaltyShare, testCase.name).toBe(want.auditPenaltyShare)
    }
  }, 600_000)

  it('explains every locked score as a sum: the starting score and each answer\'s share, none negative, adding up exactly', async () => {
    for (const [i, testCase] of cases.entries()) {
      if (i % 100 === 0) await breathe()
      const explained = explainScorecard(config, answersOf(testCase))
      for (const score of SCORE_NAMES) {
        const label = `${testCase.name} ${score}`
        const e = explained[score]
        const total = e.base + e.answers.reduce((sum, step) => sum + step.points, 0) + e.added.reduce((sum, step) => sum + step.points, 0)
        for (const step of e.added) expect(step.points, `${label} ${step.label}`).toBeGreaterThan(0)
        expect(Math.abs(e.final - testCase.expected[score]), `${label} final`).toBeLessThan(EXACT)
        expect(Math.abs(total - e.final), `${label} steps`).toBeLessThan(EXACT)
        expect(e.base, `${label} start`).toBeGreaterThanOrEqual(0)
        for (const step of e.answers) expect(step.points, `${label} ${step.key}`).toBeGreaterThanOrEqual(0)
      }
    }
  }, 1_800_000)

  // 9.101.1: the tray checks over every stored employer (each answer's real score, points of 0 or more, medal order) run in
  // ScoringLockTray1-6.test.ts, one shard each, side by side (scoringLockTray.ts).

  it("keeps each answer's worth against the others': a better answer never earns less in the tray", () => {
    // Better: more points in the scorecard as locked (each answer against its question's ordinary one).
    for (const testCase of [{ name: 'ordinary employer', changes: [] as Change[] } as LockedCase, ...lock.employers.slice(0, 120)]) {
      const matrix = scorecardMatrix(config, answersOf(testCase))
      for (const score of SCORE_NAMES) {
        // 9.18.0: what a type of organisation earns in Impact depends on the employer's other answers (a care provider's owners, a
        // staffing firm's bands: CompanyScorecard.typeTiers), so its order is checked within each employer (the medal rule above).
        // 9.101.1: only questions with an order: the scorecard's own, and the layer questions the order guard orders (layer.json
        // `orders`: depth of need, labour relations). An employer's size, the kind of job advertised, an entity's kind or a
        // nonprofit's status are neither better nor worse, and a type's points for them differ by type.
        const ordered = (key: string) => SCORE_NAMES.some((name) => config.questions[name].some((q) => q.key === key)) || Boolean(config.layer?.orders?.[key])
        for (const row of matrix[score].rows.filter((r) => r.kind !== 'list' && r.key !== 'organisation_size' && ordered(r.key) && !(score === 'impact' && r.key === 'organisation_type'))) {
          const locked = lock.optionPoints[score][row.key]
          if (!locked) continue
          // Not found changes how much of the scorecard is answered as well: only answers found are ranked.
          const known = row.options.filter((option) => option.value !== config.unknown && locked[option.value] !== undefined)
          for (const a of known) {
            for (const b of known) {
              if (locked[a.value] > locked[b.value] + 1e-6) expect(a.points, `${testCase.name} ${score} ${row.key}: ${a.value} vs ${b.value}`).toBeGreaterThanOrEqual(b.points - 1e-9)
            }
          }
        }
      }
    }
  }, 1_800_000)
})
