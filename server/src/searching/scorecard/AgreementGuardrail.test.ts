// The agreement guardrail (AgreementGuardrail.ts): Spearman on a known fixture, the types under min_n, the WAITING order, the gate.
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

type GuardrailCheck = import('./DevGuardrails.js').GuardrailCheck
const a = await import('./AgreementGuardrail.js')
const t = await import('./GuardrailThresholds.js')

/** Keys the gate measures: the md5 split puts them in the hidden half (halfOf). */
function hiddenKeys(prefix: string, n: number): string[] {
  const out: string[] = []
  for (let i = 0; out.length < n; i += 1) if (a.halfOf(`${prefix}${i}`) === 'hidden') out.push(`${prefix}${i}`)
  return out
}

beforeEach(() => {
  memory = new DatabaseSync(':memory:')
  memory.exec('CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, scorecard_json TEXT NOT NULL DEFAULT \'\')')
  t.resetThresholdsForTesting()
})

describe('Spearman rank correlation', () => {
  it('matches a hand-computed fixture with a tie (ranks 1, 2, 3.5, 5, 3.5; r = 8 / sqrt(95))', () => {
    expect(a.spearman([1, 2, 3, 4, 5], [5, 6, 7, 8, 7])).toBeCloseTo(8 / Math.sqrt(95), 6)
    expect(a.ranks([5, 6, 7, 8, 7])).toEqual([1, 2, 3.5, 5, 3.5])
  })

  it('is +1 for the same order, -1 for the reverse, and NaN with no spread', () => {
    expect(a.spearman([1, 2, 3], [10, 20, 30])).toBeCloseTo(1, 12)
    expect(a.spearman([1, 2, 3], [30, 20, 10])).toBeCloseTo(-1, 12)
    expect(Number.isNaN(a.spearman([1, 1, 1], [1, 2, 3]))).toBe(true)
  })
})

/** A stored scorecard row with the user-facing scores. */
function store(key: string, overall: number): void {
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, scorecard_json) VALUES (?, ?)')
    .run(key, JSON.stringify({ scores: { overall, impact: overall, audit: overall, qualityOfLife: overall } }))
}

/** A grade export: `pairs` is [key, score, grade, basis]. */
function exportOf(pairs: Array<[string, number, number, string]>, excluded: Record<string, string> = {}) {
  return {
    version: 2,
    excluded,
    grades: Object.fromEntries(pairs.map(([k, , g, basis]) => [k, { overall: g, impact: g, org: g, qol: g, readings: 3, basis }])),
  }
}

describe('the types under min_n are not measured, and the table', () => {
  it('a type with fewer graded employers than agreement_min_n is listed as not measured, not as failing', () => {
    const pairs = Array.from({ length: 5 }, (_, i) => ({ key: `s${i}`, type: 'tiny', scores: { overall: i, impact: i, org: i, qol: i }, grades: { overall: 5 - i, impact: 5 - i, org: 5 - i, qol: 5 - i } }))
    const table = a.agreementRows(pairs, 30, () => 0.85)
    expect(table.types).toEqual([])
    expect(table.unmeasured).toEqual([{ type: 'tiny', n: 5 }])
    expect(table.global.n).toBe(5)
    expect(table.global.rho.overall).toBeCloseTo(-1, 12)
  })
})

describe('the check', () => {
  it('waits, and still blocks, while an earlier check fails; it prints the figures for information', () => {
    for (let i = 0; i < 40; i += 1) store(`e${i}`, i)
    const grades = exportOf(Array.from({ length: 40 }, (_, i): [string, number, number, string] => [`e${i}`, i, i, 'hand']))
    const check = a.agreementCheck(memory, [{ name: 'categories', ok: false, summary: '', lines: [] }], grades, () => 'big')
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/^WAITING: not measured until the employer data is complete and the medal re-balance is recorded/)
    expect(check.summary).toMatch(/categories/)
    const hidden = Array.from({ length: 40 }, (_, i) => `e${i}`).filter((k) => a.halfOf(k) === 'hidden').length
    expect(check.lines.join(' ')).toMatch(new RegExp(`measured on the hidden half .* ALL ${hidden} graded employers, overall 1\\.000`))
    expect(check.lines.join(' ')).toMatch(/for information, the shown half/)
  })

  it('once the earlier checks pass, gates the global value and each measured type; a lowered type row with a reason passes', () => {
    // Type 'big': 200 employers ordered alike. Type 'odd': 30 employers whose grades run against their scores (rho -1).
    const bigKeys = hiddenKeys('b', 200)
    const oddKeys = hiddenKeys('o', 30)
    bigKeys.forEach((k, i) => store(k, i))
    oddKeys.forEach((k, i) => store(k, 200 + i))
    const pairs: Array<[string, number, number, string]> = [
      ...bigKeys.map((k, i): [string, number, number, string] => [k, i, i, 'model']),
      ...oddKeys.map((k, i): [string, number, number, string] => [k, 200 + i, 229 - i, 'hand']),
      ['earlier-one', 1, 1, 'earlier'],
    ]
    store('earlier-one', 1)
    const typeOf = (key: string) => (key.startsWith('o') ? 'odd' : 'big')
    const grades = exportOf(pairs)
    const pass: GuardrailCheck[] = [{ name: 'x', ok: true, summary: '', lines: [] }]
    const failing = a.agreementCheck(memory, pass, grades, typeOf)
    expect(failing.ok).toBe(false)
    expect(failing.lines.join(' ')).toMatch(/type odd \(30\)/)
    expect(failing.lines.join(' ')).not.toMatch(/earlier-one/)
    expect(failing.fix).toMatch(/threshold set agreement TYPE VALUE --reason/)

    const setAt = new Date().toISOString()
    memory.prepare('INSERT INTO guardrail_thresholds VALUES (?, ?, ?, ?, ?, ?)').run('agreement', 'odd', -1, 'a test: this type reads against its scores by design', 'test', setAt)
    const file = join(mkdtempSync(join(tmpdir(), 'signoffs-')), 'owner_signoffs.txt')
    writeFileSync(file, `${setAt.slice(0, 10)} check=agreement scope=odd value=-1 the owner: this type reads against its scores by design\n`)
    process.env.JSFG_OWNER_SIGNOFFS = file
    try {
      t.resetThresholdsForTesting()
      const lowered = a.agreementCheck(memory, pass, grades, typeOf)
      expect(lowered.ok).toBe(true)
      expect(lowered.summary).toMatch(/in all 2 measured types/)
    } finally {
      delete process.env.JSFG_OWNER_SIGNOFFS
      t.resetThresholdsForTesting()
    }
  })
})
