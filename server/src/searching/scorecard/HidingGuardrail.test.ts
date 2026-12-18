/**
 * The hiding guardrail (HidingGuardrail.ts; the owner, 2026-10-29): every employer the hide rules hide is hidden by the live site's own
 * code under every name it is reached by. A red-flagged employer and a clean one, as ProductionHidingApi.test.ts sets them up: the check
 * passes when the live code hides the one and shows the other, and fails on a leak, a name the hidden employer's jobs carry that the
 * live job filter doesn't resolve to it.
 */
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { getCacheDb } from '../../database/connection.js'
import { clearEmployerScorecard, saveEmployerScorecard, type EmployerScorecard } from './EmployerScorecardStore.js'
import { forgetRedFlags } from './RedFlagHiding.js'
import { hidingCheck, hidingVerdicts } from './HidingGuardrail.js'

const HIDDEN = 'Hidden Quay Co'
const OPEN = 'Open Quay Co'

const hiddenCard = {
  promptVersion: '8.0', scorecardVersion: 'v11', answers: { audit: { worker_protection: 'serious', regulatory_enforcement: 'severe' } },
  sources: [], scores: { audit: 80, impact: 80, qualityOfLife: 80, overall: 80 }, savedAtMs: Date.parse('2026-10-20T00:00:00Z'),
} as unknown as EmployerScorecard
const openCard = {
  promptVersion: '8.0', scorecardVersion: 'v11', answers: { audit: { worker_protection: 'strong' } },
  sources: [], scores: { audit: 80, impact: 80, qualityOfLife: 80, overall: 80 }, savedAtMs: Date.parse('2026-10-20T00:00:00Z'),
} as unknown as EmployerScorecard

const KEYS = [HIDDEN.toLowerCase(), OPEN.toLowerCase()]
const env = process.env.NODE_ENV

describe('hiding enforced: the live site hides every employer the rules hide', () => {
  beforeAll(() => {
    const insert = getCacheDb().prepare(`INSERT OR REPLACE INTO scraped_employer_cache (employer_key, name, ai_summary, ai_red_flag_summary, ai_score,
      ai_red_flag_score, ai_impact_summary, ai_impact_score, employee_qol_score, employee_qol_summary, updated_at_ms)
      VALUES (?, ?, '', '', 0, 0, '', 0, 0, '', ?)`)
    for (const name of [HIDDEN, OPEN]) insert.run(name.toLowerCase(), name, Date.now())
    for (const key of KEYS) clearEmployerScorecard(key)
    saveEmployerScorecard(HIDDEN.toLowerCase(), hiddenCard)
    saveEmployerScorecard(OPEN.toLowerCase(), openCard)
    forgetRedFlags()
  })

  afterAll(() => {
    process.env.NODE_ENV = env
    for (const key of KEYS) clearEmployerScorecard(key)
    getCacheDb().prepare('DELETE FROM scraped_employer_cache WHERE employer_key IN (?, ?)').run(...KEYS)
    forgetRedFlags()
  })

  it('passes when the live code hides the flagged employer and shows the other (and the control runs)', () => {
    const check = hidingCheck(KEYS, { index: null })
    expect(check.ok).toBe(true)
    const { verdicts, controlPassed } = hidingVerdicts(KEYS, { index: null })
    expect(controlPassed).toBe(true)
    expect(verdicts.find((v) => v.key === HIDDEN.toLowerCase())).toMatchObject({ shouldHide: true, shownAs: [] })
    expect(verdicts.find((v) => v.key === OPEN.toLowerCase())).toMatchObject({ shouldHide: false, hiddenAs: [] })
  })

  it('fails on a leak: the hidden employer\'s indexed jobs carry a name the live filter shows', () => {
    const index = (key: string) => (key === HIDDEN.toLowerCase() ? ['Hidden Quay Company Ltd'] : [])
    const check = hidingCheck(KEYS, { index })
    expect(check.ok).toBe(false)
    expect(check.lines.join('\n')).toContain('leak: hidden quay co')
    expect(check.lines.join('\n')).toContain('Hidden Quay Company Ltd')
  })

  it('runs the live site\'s code as production and leaves the environment as it was', () => {
    process.env.NODE_ENV = 'test'
    hidingCheck(KEYS, { index: null })
    expect(process.env.NODE_ENV).toBe('test')
  })
})
