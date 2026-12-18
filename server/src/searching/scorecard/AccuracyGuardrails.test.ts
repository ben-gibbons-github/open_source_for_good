// The accuracy guardrails (AccuracyGuardrails.ts; guardrails.md "Answer accuracy"). In-memory databases and temp files only. The shared cases
// (python/tests/fixtures/accuracy_cases.json) are the ones python/tests/test_accuracy_guard.py runs: the two sides cannot drift.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

const accuracy = await import('./AccuracyGuardrails.js')
const { loadScorecardConfig } = await import('./CompanyScorecard.js')
const { setHandAnswersForTesting } = await import('./HandAnswers.js')
const { guardrailReport, setGuardrailFilesForTesting } = await import('./DevGuardrails.js')

const config = loadScorecardConfig()
const here = path.dirname(fileURLToPath(import.meta.url))
const CASES = JSON.parse(readFileSync(path.resolve(here, '../../../../python/tests/fixtures/accuracy_cases.json'), 'utf8')).cases as Array<{
  name: string; reasons: string[]; answers: Record<string, any>; summaries: Record<string, string>; items: number[]; notme: number[]; facts?: any; employer: string }>
let dir: string
let factsFile: string

function freshDb(): DatabaseSync {
  const db = new DatabaseSync(':memory:')
  db.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '',
             ai_red_flag_summary TEXT NOT NULL DEFAULT '', ai_impact_summary TEXT NOT NULL DEFAULT '', employee_qol_summary TEXT NOT NULL DEFAULT '');
           CREATE TABLE ai_batch_items (local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, answer TEXT, applied_at_ms INTEGER, PRIMARY KEY (local_id, task, key));`)
  return db
}

const CLEAN = { audit: 'Acme runs clinics in two states [1][2]. The search results held no lawsuit or fine against it.', impact: 'Acme serves patients in Ohio [1].', qol: 'Staff reviews rate it 3.8 out of 5 [2].' }

function add(key: string, answers: Record<string, any>, summaries: Record<string, string> = CLEAN, sources = [1, 2, 3], savedAtMs = 1_000_000, name = 'Acme'): void {
  const card = { scorecardVersion: 'v11', answers, scores: {}, sources: sources.map((n) => ({ n })), savedAtMs }
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, name, scorecard_json, ai_red_flag_summary, ai_impact_summary, employee_qol_summary) VALUES (?, ?, ?, ?, ?, ?)')
    .run(key, name, JSON.stringify(card), summaries.audit ?? '', summaries.impact ?? '', summaries.qol ?? '')
}
const clean = () => ({ audit: { organisation_size: 'medium_100_to_999', staff_count: 150, legal_severity_source: 3 }, qualityOfLife: {}, impact: { reach: 'silver', reach_source: 1 } })
const facts = (employers: Record<string, unknown>) => writeFileSync(factsFile, JSON.stringify({ version: 1, exportedAt: '2026-10-25T10:00:00+00:00', employers }))
const named = (checks: Array<{ name: string }>, title: string) => checks.find((c) => c.name === `accuracy: ${title}`) as any

beforeEach(() => {
  memory = freshDb()
  dir = mkdtempSync(path.join(tmpdir(), 'accuracy-'))
  factsFile = path.join(dir, 'accuracy_facts.json')
  accuracy.setAccuracyFactsFileForTesting(factsFile)
  setHandAnswersForTesting({}, {})
})
afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  accuracy.setAccuracyFactsFileForTesting(undefined)
  accuracy.setAccuracyChecksForTesting(undefined)
  setHandAnswersForTesting(null)
})

describe('the cases python/tests/test_accuracy_guard.py runs too', () => {
  for (const c of CASES) {
    it(c.name, () => {
      const got = accuracy.answerProblems({ answers: c.answers, summaries: c.summaries, items: new Set(c.items), notme: c.notme, facts: c.facts, employer: c.employer })
      expect([...new Set(Object.values(got).flatMap((list) => list.map((p) => p.reason)))].sort()).toEqual([...c.reasons].sort())
    })
  }
})

describe('the shared rules', () => {
  it('give the same bands as the numbers', () => {
    expect(accuracy.sizeOf(9)).toBe('micro_under_10')
    expect(accuracy.sizeOf(1000)).toBe('large_1000_plus')
    expect(accuracy.reachOf(99)).toBeNull()
    expect(accuracy.reachOf(100)).toBe('bronze')
    expect(accuracy.summaryNumbers('a [3][4, 5] and [7-9]')).toEqual([3, 4, 5, 7, 9])
  })
})

describe('a name in a stored summary (the server-only part)', () => {
  it('is found by PeopleRedaction\'s rules and fails clean summaries', () => {
    const summaries = { ...CLEAN, audit: 'Acme runs clinics in two states [1][2]. Its CEO Jane Rodriguez was named in a suit [3].' }
    const found = accuracy.personProblems(summaries, 'Acme')
    expect(found.map((p) => p.reason)).toContain('names a person')
    add('acme', clean(), summaries)
    const result = accuracy.accuracyScan(memory as never, config)
    const check = named(accuracy.accuracyChecksFrom(result), 'clean summaries')
    expect(check.ok).toBe(false)
    expect(check.lines.join('\n')).toMatch(/names a person: 1/)
    expect(check.fix).toMatch(/hand_score\.py update/)
  })
})

describe('the scan over stored scorecards', () => {
  it('passes a clean employer in every check', () => {
    add('acme', clean())
    facts({})
    const checks = accuracy.accuracyChecks(memory as never, config)
    expect(checks).toHaveLength(6)
    expect(checks.every((c) => c.ok)).toBe(true)
  })

  it('fails each check with counts by reason, 20 examples at most, and a fix', () => {
    for (let i = 0; i < 25; i += 1) add(`bad ${i}`, { ...clean(), audit: { ...clean().audit, governance_source: 9 } })
    facts({})
    const check = named(accuracy.accuracyChecks(memory as never, config), 'every cited item exists')
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/25 fail/)
    expect(check.lines[0]).toBe('FAIL level cites a missing item: 25')
    const examples = check.lines.find((l: string) => l.startsWith('examples'))!
    expect(examples).toMatch(/\.\.\. \(25\)/)
    expect(examples.split('; ')).toHaveLength(21)
    expect(check.fix).toMatch(/hand_score\.py update/)
  })

  it('reads an item from the hand answers\' own sources, and a notme item from the exported facts', () => {
    add('acme', { ...clean(), audit: { ...clean().audit, governance_source: 7 } })
    setHandAnswersForTesting({ acme: { savedAtMs: 1_000_000, answers: {}, sources: [{ n: 7 } as never] } })
    facts({})
    expect(named(accuracy.accuracyChecks(memory as never, config), 'every cited item exists').ok).toBe(true)
    setHandAnswersForTesting({})
    facts({ acme: { savedAtMs: 1_000_000, notme: [3], helped: { state: 'unknown' } } })
    add('beta', { ...clean(), audit: { ...clean().audit, governance_source: 3 } })
    facts({ beta: { savedAtMs: 1_000_000, notme: [3] } })
    const check = named(accuracy.accuracyChecks(memory as never, config), 'every cited item exists')
    expect(check.ok).toBe(false)
    expect(check.lines.join('\n')).toMatch(/level on a notme item: 2/)   // beta: legal_severity and governance both cite item 3
  })

  it('uses exported facts only for the answer they were made for', () => {
    add('acme', { ...clean(), impact: { reach: 'bronze' } }, CLEAN, [1, 2, 3], 2_000_000)
    facts({ acme: { savedAtMs: 1_000_000, notme: [], helped: { state: 'counted', count: 5000, unit: 'people', people: 5000, scope: 'whole', item: 1, what: 'patients' } } })
    expect(named(accuracy.accuracyChecks(memory as never, config), 'figures match levels').ok).toBe(true)
    facts({ acme: { savedAtMs: 2_000_000, notme: [], helped: { state: 'counted', count: 5000, unit: 'people', people: 5000, scope: 'whole', item: 1, what: 'patients' } } })
    expect(named(accuracy.accuracyChecks(memory as never, config), 'figures match levels').ok).toBe(false)
  })

  it('fails the ledger export for a hand answer without a row for its current answer', () => {
    add('acme', clean())
    memory.prepare(`INSERT INTO ai_batch_items (local_id, task, key, answer, applied_at_ms) VALUES ('hand-2026-10-25-hk-1', 'company-ai', 'acme', '{}', 5)`).run()
    facts({})
    let check = named(accuracy.accuracyChecks(memory as never, config), 'ledger facts exported')
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/1 without a row/)
    expect(check.fix).toMatch(/accuracy_guard\.py export/)
    facts({ acme: { savedAtMs: 1_000_000, notme: [] } })
    check = named(accuracy.accuracyChecks(memory as never, config), 'ledger facts exported')
    expect(check.ok).toBe(true)
    accuracy.setAccuracyFactsFileForTesting(path.join(dir, 'missing.json'))
    check = named(accuracy.accuracyChecks(memory as never, config), 'ledger facts exported')
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/missing/)
  })
})

describe('joined into the guardrails and the release gate', () => {
  it('guardrailReport carries the six accuracy checks (the dev start exits on any failure)', () => {
    add('acme', { ...clean(), audit: { ...clean().audit, governance_source: 9 } })
    facts({})
    setGuardrailFilesForTesting({ readerGrades: path.join(dir, 'g.json'), rankOrder: path.join(dir, 'r.json') })
    accuracy.setAccuracyChecksForTesting(undefined)
    const report = guardrailReport({ db: memory as never, config, production: false })
    const mine = report.checks.filter((c) => c.name.startsWith('accuracy: '))
    expect(mine).toHaveLength(6)
    expect(mine.filter((c) => !c.ok).map((c) => c.name)).toEqual(['accuracy: every cited item exists'])
  }, 900_000)

  it('refuses the release start with the counts and exits 1, and lets a clean database launch', () => {
    add('acme', { ...clean(), audit: { ...clean().audit, governance_source: 9 } })
    facts({})
    const exit = vi.fn()
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    accuracy.refuseLaunchWithoutAccuracy(exit as never, { db: memory as never, config, production: true })
    expect(exit).toHaveBeenCalledWith(1)
    expect(errors.mock.calls.flat().join('\n')).toMatch(/every cited item exists[\s\S]*FAIL level cites a missing item: 1[\s\S]*to fix: /)
    errors.mockRestore()
    memory = freshDb()
    add('acme', clean())
    const ok = vi.fn()
    const log = vi.spyOn(console, 'log').mockImplementation(() => undefined)
    accuracy.refuseLaunchWithoutAccuracy(ok as never, { db: memory as never, config, production: true })
    expect(ok).not.toHaveBeenCalled()
    log.mockRestore()
  })

  it('does nothing in dev (the dev server runs the checks with its guardrails)', () => {
    const exit = vi.fn()
    expect(accuracy.refuseLaunchWithoutAccuracy(exit as never, { db: memory as never, config, production: false })).toBeNull()
    expect(exit).not.toHaveBeenCalled()
  })
})
