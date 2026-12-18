// The scoring lock's tray checks over every stored employer (9.101.1): ScoringLockTray<N>.test.ts each run one shard, so
// vitest runs them side by side (one employer's tray, with a what-if score for each of its answers, takes ~0.1 s; 13,500
// of them in one file passed its 30-minute limit). One tray is built per employer and read by all three checks. Test
// support only: nothing in the server imports this file.
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadScorecardConfig, SCORE_NAMES, scoreScorecard, scorecardMatrix, type ScorecardAnswers } from './CompanyScorecard.js'

type Change = [owner: string, key: string, value: unknown]
interface LockedCase { name: string; changes: Change[]; expected: Record<string, number> }
const EXACT = 1e-9

export const TRAY_SHARDS = 6

/** Yields to the event loop now and then: a minutes-long synchronous run starves vitest's worker calls ("Timeout calling onTaskUpdate"). */
export const breathe = () => new Promise<void>((resolve) => setImmediate(resolve))

export async function trayChecks(shard: number, of = TRAY_SHARDS): Promise<{ realScore: string[]; points: string[]; medals: string[]; checked: number }> {
  const lock = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'scoring_lock.json'), 'utf8')) as {
    reference: ScorecardAnswers; employers: LockedCase[]
  }
  const answersOf = (testCase: LockedCase): ScorecardAnswers => {
    const out: ScorecardAnswers = JSON.parse(JSON.stringify(lock.reference))
    for (const [owner, key, value] of testCase.changes) {
      if (owner === 'tags') out.tags = value
      else out[owner] = { ...(out[owner] ?? {}), [key]: value }
    }
    return out
  }
  const config = loadScorecardConfig()
  const realScore: string[] = []
  const points: string[] = []
  const medals: string[] = []
  let checked = 0
  for (const [i, testCase] of lock.employers.entries()) {
    if (i % of !== shard) continue
    if (++checked % 20 === 0) await breathe()
    const answers = answersOf(testCase)
    const matrix = scorecardMatrix(config, answers)
    for (const score of SCORE_NAMES) {
      const label = `${testCase.name} ${score}`
      const m = matrix[score]
      // Each answer's real score: the employer's own, and the scorer's score with another answer instead.
      if (Math.abs(m.final - testCase.expected[score]) >= EXACT) realScore.push(`${label}: tray ${m.final} vs locked ${testCase.expected[score]}`)
      for (const row of m.rows) {
        const chosen = row.options.filter((option) => option.chosen)
        if (row.kind !== 'list' && chosen.length !== 1) realScore.push(`${label} ${row.key}: ${chosen.length} chosen`)
        for (const option of row.options) {
          if (option.points < 0) points.push(`${label} ${row.key}=${option.value}: ${option.points}`)
          if (option.score === undefined) continue
          // The part the answer lives in: its scorecard question's, else the layer question's own (9.101.1: a layer question
          // of another part, labour_relations in Org Health's tray, is set where it is read).
          const owner = SCORE_NAMES.find((name) => config.questions[name].some((q) => q.key === row.key)) ?? row.part ?? score
          let variant: ScorecardAnswers
          if (row.kind === 'list') {
            const field = row.key === 'tags' ? 'tag' : 'item'
            const current = ((row.key === 'tags' ? answers.tags : answers[score]?.[row.key]) ?? []) as Array<Record<string, string>>
            const toggled = option.chosen ? current.filter((entry) => entry[field] !== option.value) : [...current, { [field]: option.value }]
            variant = row.key === 'tags' ? { ...answers, tags: toggled } : { ...answers, [score]: { ...answers[score], [row.key]: toggled } }
          } else if (option.chosen) {
            variant = answers
          } else {
            // "Not covered" is no answer, unless the question has a level of that name (ownership's `unknown`, the gravity's).
            const question = config.questions[owner].find((q) => q.key === row.key)
            const ownLevel = question ? question.levels.some((level) => level.name === config.unknown) : row.part !== undefined
            const value = option.value === config.unknown && !ownLevel ? null : row.kind === 'number' ? Number(option.value) : option.value
            variant = { ...answers, [owner]: { ...answers[owner], [row.key]: value } }
            // "No legal matters found" clears the legal status, pattern and recency with it.
            const legal = question
            if (row.key === config.uncitedLegalKey && value === legal?.fallback) variant = { ...variant, [owner]: { ...variant[owner], ...config.legalReset } }
          }
          const real = scoreScorecard(config, variant)[score]
          if (Math.abs(option.score - real) >= EXACT) realScore.push(`${label} ${row.key}=${option.value}: tray ${option.score} vs ${real}`)
        }
        if (row.kind !== 'list' && chosen.length === 1 && Math.abs(chosen[0].points - row.points) >= EXACT) points.push(`${label} ${row.key}: chosen ${chosen[0].points} vs row ${row.points}`)
        // A higher medal never scores or earns less than a lower one.
        const medalled = row.options.filter((option) => option.medal !== undefined && option.score !== undefined)
        for (let j = 1; j < medalled.length; j++) {
          const [higher, lower] = [medalled[j - 1], medalled[j]]
          if (higher.medal! > lower.medal! && (higher.score! < lower.score! - 0.5 || higher.points < lower.points - 1e-9)) {
            medals.push(`${label}.${row.key}: ${higher.name} ${higher.score!.toFixed(1)} (${higher.points.toFixed(3)}) < ${lower.name} ${lower.score!.toFixed(1)} (${lower.points.toFixed(3)})`)
          }
        }
      }
    }
  }
  return { realScore, points, medals, checked }
}
