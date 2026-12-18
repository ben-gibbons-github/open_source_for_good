// The legal double check (LegalChecks.ts; the owner, 2026-10-25): columns, stamping, the release server's gate and its
// stop, the dev summary. Every test uses its own in-memory database: server tests once wrote the live one.
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

const { assertLegalChecks, checkHolds, ensureLegalColumns, formatLegalReport, legalCheckReport, legalSummary, LegalCheckError, LEGAL_LEVELS,
  refuseLaunchWithoutLegalChecks, resetLegalSummaryForTesting, setLegalChecksFileForTesting, stampLegalChecks, stopIfSavedBehindCheck } = await import('./LegalChecks.js')
const { saveEmployerScorecard } = await import('./EmployerScorecardStore.js')
const { scoredWith } = await import('./ScoredWith.js')

type Entry = { savedAtMs: number; checkedAtMs: number; negatives: number; worst: (typeof LEGAL_LEVELS)[number] }
const DAY = 86_400_000
const T0 = Date.UTC(2026, 9, 20)

function card(savedAtMs: number) {
  return { promptVersion: '8.0', scorecardVersion: 'v11', answers: {}, scores: { audit: 50, impact: 50, qualityOfLife: 50 }, sources: [], dropped: 0, savedAtMs } as never
}

function addEmployer(key: string, savedAtMs: number): void {
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, name, scorecard_json) VALUES (?, ?, ?)').run(key, key.toUpperCase(), JSON.stringify(card(savedAtMs)))
}

const entry = (savedAtMs: number, checkedAtMs: number, negatives = 0, worst: Entry['worst'] = 'none'): Entry => ({ savedAtMs, checkedAtMs, negatives, worst })

beforeEach(() => {
  memory = new DatabaseSync(':memory:')
  memory.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '',
    scorecard_prompt_version TEXT NOT NULL DEFAULT '')`)
  setLegalChecksFileForTesting(null)
  resetLegalSummaryForTesting()
})
afterEach(() => {
  setLegalChecksFileForTesting(undefined)
  vi.unstubAllEnvs()
})

describe('the check', () => {
  it('holds only for the answer it was made on, on or after its evidence score date', () => {
    expect(checkHolds(entry(T0, T0), T0)).toBe(true)
    expect(checkHolds(entry(T0, T0 + DAY), T0)).toBe(true)
    expect(checkHolds(entry(T0, T0 - 1), T0)).toBe(false)
    expect(checkHolds(entry(T0, T0 + DAY), T0 + 1)).toBe(false)   // a newer answer
    expect(checkHolds(undefined, T0)).toBe(false)
    expect(checkHolds(entry(0, 0), 0)).toBe(false)
  })

  it('stamps the three columns for matching checks and clears the rest', () => {
    addEmployer('a', T0)
    addEmployer('b', T0)
    addEmployer('c', T0)
    const entries = new Map([['a', entry(T0, T0 + DAY, 2, 'serious')], ['b', entry(T0 - DAY, T0, 1, 'minor')]])
    expect(stampLegalChecks(memory, entries)).toBe(1)
    const row = (k: string) => memory.prepare('SELECT legal_check_at AS c, negatives_attributed AS n, worst_negative_severity AS w FROM scraped_employer_cache WHERE employer_key = ?').get(k)
    expect({ ...(row('a') as object) }).toEqual({ c: T0 + DAY, n: 2, w: 'serious' })
    expect({ ...(row('b') as object) }).toEqual({ c: 0, n: 0, w: '' })
    expect(stampLegalChecks(memory, entries)).toBe(0)
    // a check withdrawn from the file is cleared
    expect(stampLegalChecks(memory, new Map())).toBe(1)
    expect((row('a') as { c: number }).c).toBe(0)
  })

  it('reports who is behind, with counts', () => {
    addEmployer('a', T0)
    addEmployer('b', T0)
    const report = legalCheckReport(memory, new Map([['a', entry(T0, T0, 3, 'moderate')]]))
    expect(report).toMatchObject({ total: 2, current: 1, negatives: 3, byWorst: { moderate: 1 } })
    expect(report.behind.map((b) => b.key)).toEqual(['b'])
    expect(formatLegalReport(report)).toContain('1 not')
  })
})

describe('the release server gate', () => {
  it('refuses to launch (exit 1) while any employer lacks a current check', () => {
    addEmployer('a', T0)
    addEmployer('b', T0)
    const exit = vi.fn()
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    refuseLaunchWithoutLegalChecks(exit as never, { db: memory, entries: new Map([['a', entry(T0, T0)]]), production: true })
    expect(exit).toHaveBeenCalledWith(1)
    expect(spy.mock.calls.flat().join('\n')).toContain('b (evidence scored')
    spy.mockRestore()
    expect(() => assertLegalChecks({ db: memory, entries: new Map() })).toThrow(LegalCheckError)
  })

  it('launches when every employer is checked, and does nothing outside production', () => {
    addEmployer('a', T0)
    const exit = vi.fn()
    const entries = new Map([['a', entry(T0, T0 + 1)]])
    const log = vi.spyOn(console, 'log').mockImplementation(() => undefined)
    expect(refuseLaunchWithoutLegalChecks(exit as never, { db: memory, entries, production: true })?.current).toBe(1)
    expect(refuseLaunchWithoutLegalChecks(exit as never, { db: memory, entries: new Map(), production: false })).toBeNull()
    log.mockRestore()
    expect(exit).not.toHaveBeenCalled()
  })

  it('a database without scorecards launches', () => {
    expect(assertLegalChecks({ db: memory, entries: new Map() }).total).toBe(0)
  })

  it('stops the running release server when a newer score arrives, and not in dev', () => {
    addEmployer('a', T0)
    ensureLegalColumns(memory)
    stampLegalChecks(memory, new Map([['a', entry(T0, T0 + DAY)]]))
    const exit = vi.fn()
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    expect(stopIfSavedBehindCheck('a', T0, exit, true, memory)).toBe(false)
    expect(stopIfSavedBehindCheck('a', T0 + 2 * DAY, exit, true, memory)).toBe(true)
    expect(exit).toHaveBeenCalledWith(1)
    exit.mockClear()
    expect(stopIfSavedBehindCheck('a', T0 + 2 * DAY, exit, false, memory)).toBe(false)
    expect(exit).not.toHaveBeenCalled()
    spy.mockRestore()
  })

  it('saveEmployerScorecard in production stops the process for an unchecked save, never in dev', () => {
    addEmployer('a', T0)
    const exit = vi.spyOn(process, 'exit').mockImplementation((() => undefined) as never)
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    saveEmployerScorecard('a', card(T0 + DAY))
    expect(exit).not.toHaveBeenCalled()   // vitest's NODE_ENV is 'test'
    vi.stubEnv('NODE_ENV', 'production')
    saveEmployerScorecard('a', card(T0 + 2 * DAY))
    expect(exit).toHaveBeenCalledWith(1)
    exit.mockRestore()
    spy.mockRestore()
  })
})

describe('dev', () => {
  it('summarises the employers behind for the popover, without exiting', () => {
    for (const k of ['a', 'b', 'c']) addEmployer(k, T0)
    const exit = vi.spyOn(process, 'exit').mockImplementation((() => undefined) as never)
    const summary = legalSummary(memory, 1000)
    expect(summary).toMatchObject({ total: 3, current: 0, behind: 3, command: expect.stringContaining('legal_check.py') })
    expect(summary.examples).toHaveLength(3)
    expect(exit).not.toHaveBeenCalled()
    exit.mockRestore()
  })

  it('shows the check in the medals debug block', () => {
    addEmployer('a', T0)
    stampLegalChecks(memory, new Map([['a', entry(T0, T0 + DAY, 2, 'serious')]]))
    const sw = scoredWith('a', card(T0) as never, { layer: undefined } as never, memory as never, null)
    expect(sw).toMatchObject({ negativesAttributed: 2, worstNegativeSeverity: 'serious', legalCheckCurrent: true })
    expect(sw.legalCheckAt).toMatch(/2026-10-21/)
  })
})
