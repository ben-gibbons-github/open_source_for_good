// The thresholds table (GuardrailThresholds.ts, guardrails.md "Thresholds table"): seeding, the reason rule, the loader's refusals.
// Every test uses its own in-memory database (the server's own database is never written by a test).
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

const t = await import('./GuardrailThresholds.js')

beforeEach(() => {
  memory = new DatabaseSync(':memory:')
  t.resetThresholdsForTesting()
  t.seedThresholds(memory)
})

const rowsOf = () => t.thresholdRows(memory)

describe('seeding', () => {
  it('seeds every declared threshold once, at the global value, and never overwrites a changed one', () => {
    expect(rowsOf().length).toBe(t.THRESHOLD_SEEDS.length)
    expect(t.thresholdRows(memory).find((r) => r.check === 'agreement' && r.scope === 'global')?.value).toBe(0.85)
    expect(t.thresholdRows(memory).find((r) => r.check === 'agreement_min_n')?.value).toBe(30)
    t.setThreshold(memory, { check: 'disk_floor_gb', scope: 'global', value: 25, reason: 'owner asked for more room', setBy: 'test' })
    t.seedThresholds(memory)
    expect(rowsOf().find((r) => r.check === 'disk_floor_gb')?.value).toBe(25)
    expect(rowsOf().length).toBe(t.THRESHOLD_SEEDS.length)
  })

  it('seeds no per-type agreement row (every type starts at the global 0.85)', () => {
    expect(rowsOf().filter((r) => r.check === 'agreement' && r.scope !== 'global')).toEqual([])
  })
})

describe('the reason rule', () => {
  it('refuses an empty reason when setting a value, even when lowering a per-type agreement row', () => {
    expect(() => t.setThreshold(memory, { check: 'agreement', scope: 'hospital_or_health_system', value: 0.8, reason: '  ', setBy: 'test' }))
      .toThrow(/reason is required/)
    expect(rowsOf().some((r) => r.scope === 'hospital_or_health_system')).toBe(false)
  })

  it('the table itself refuses a blank reason (the CHECK constraint)', () => {
    expect(() => memory.prepare("INSERT INTO guardrail_thresholds VALUES ('agreement', 'school_or_district', 0.8, ' ', 'x', 'y')").run()).toThrow()
  })

  it('accepts a lowered per-type row with a reason AND the owner sign-off, and a type without a row reads the global value', () => {
    const today = new Date().toISOString().slice(0, 10)
    const signoff = t.parseSignoffs(`${today} check=agreement scope=hospital_or_health_system value=0.8 the owner: the reader ceiling is lower`)
    expect(() => t.setThreshold(memory, { check: 'agreement', scope: 'hospital_or_health_system', value: 0.8, reason: 'the reader ceiling for this type is lower', setBy: 'test' }, []))
      .toThrow(/no owner sign-off/)
    t.setThreshold(memory, { check: 'agreement', scope: 'hospital_or_health_system', value: 0.8, reason: 'the reader ceiling for this type is lower', setBy: 'test' }, signoff)
    const file = join(mkdtempSync(join(tmpdir(), 'signoffs-')), 'owner_signoffs.txt')
    writeFileSync(file, `${today} check=agreement scope=hospital_or_health_system value=0.8 the owner: the reader ceiling is lower\n`)
    process.env.JSFG_OWNER_SIGNOFFS = file
    try {
      t.resetThresholdsForTesting()
      t.loadThresholds(memory)
      expect(t.threshold('agreement', 'hospital_or_health_system')).toBe(0.8)
      expect(t.threshold('agreement', 'school_or_district')).toBe(0.85)
    } finally {
      delete process.env.JSFG_OWNER_SIGNOFFS
      t.resetThresholdsForTesting()
    }
  })

  it('the sign-off file: a line names check, scope, value and date; a comment or a line that does not match is ignored', () => {
    const parsed = t.parseSignoffs('# the owner\n2026-10-27 check=agreement scope=school_or_district value=0.8 owner, 2026-10-27\nsomething else\n')
    expect(parsed).toEqual([expect.objectContaining({ date: '2026-10-27', check: 'agreement', scope: 'school_or_district', value: 0.8 })])
  })

  it("a lowered per-type row needs a sign-off whose date is the row's own set_at date, with the same value", () => {
    const row = { check: 'agreement', scope: 'school_or_district', value: 0.8, reason: 'a reason', setBy: 'x', setAt: '2026-10-27T10:00:00.000Z' }
    const rows = [
      ...t.THRESHOLD_SEEDS.filter((seed) => seed.check !== 'agreement').map((seed) => ({ check: seed.check, scope: 'global', value: seed.value, reason: seed.reason, setBy: 'seed', setAt: 'seed' })),
      { check: 'agreement', scope: 'global', value: 0.85, reason: 'r', setBy: 'seed', setAt: 'seed' },
      row,
    ]
    expect(t.thresholdProblems(rows, t.THRESHOLD_SEEDS, [])).toEqual([expect.stringMatching(/no owner sign-off/)])
    expect(t.thresholdProblems(rows, t.THRESHOLD_SEEDS, t.parseSignoffs('2026-10-27 check=agreement scope=school_or_district value=0.8 ok'))).toEqual([])
    expect(t.thresholdProblems(rows, t.THRESHOLD_SEEDS, t.parseSignoffs('2026-10-26 check=agreement scope=school_or_district value=0.8 ok'))).toHaveLength(1)
    expect(t.thresholdProblems(rows, t.THRESHOLD_SEEDS, t.parseSignoffs('2026-10-27 check=agreement scope=school_or_district value=0.7 ok'))).toHaveLength(1)
  })

  it('refuses a threshold the guardrails do not read, a bad scope, a non-number, and a type scope on a global-only threshold', () => {
    expect(() => t.setThreshold(memory, { check: 'made_up', scope: 'global', value: 1, reason: 'x', setBy: 'test' })).toThrow(/not a threshold/)
    expect(() => t.setThreshold(memory, { check: 'agreement', scope: 'Not A Type', value: 0.8, reason: 'x', setBy: 'test' })).toThrow(/scope/)
    expect(() => t.setThreshold(memory, { check: 'agreement', scope: 'global', value: Number.NaN, reason: 'x', setBy: 'test' })).toThrow(/not a number/)
    expect(() => t.setThreshold(memory, { check: 'disk_floor_gb', scope: 'school_or_district', value: 5, reason: 'x', setBy: 'test' })).toThrow(/only a global row/)
  })
})

describe('the loader refuses a bad table', () => {
  const good = () => rowsOf()

  it('a per-type agreement row below the global value with no reason', () => {
    const rows = [...good(), { check: 'agreement', scope: 'school_or_district', value: 0.7, reason: '', setBy: 'x', setAt: 'y' }]
    expect(t.thresholdProblems(rows).join(' ')).toMatch(/school_or_district.*below the global 0.85, with no reason/)
  })

  it('a row with no reason at all', () => {
    const rows = good().map((r) => (r.check === 'disk_floor_gb' ? { ...r, reason: '   ' } : r))
    expect(t.thresholdProblems(rows).join(' ')).toMatch(/disk_floor_gb \(global\) has no reason/)
  })

  it('a missing global row, and a value that is not a number', () => {
    expect(t.thresholdProblems(good().filter((r) => r.check !== 'disk_floor_gb')).join(' ')).toMatch(/disk_floor_gb \(global\) is missing/)
    expect(t.thresholdProblems(good().map((r) => (r.check === 'disk_floor_gb' ? { ...r, value: Number.NaN } : r))).join(' ')).toMatch(/not a number/)
  })

  it('an impact bar that differs from the site constant it mirrors', () => {
    const rows = good().map((r) => (r.check === 'impact_tile_min_impact' ? { ...r, value: 60 } : r))
    expect(t.thresholdProblems(rows).join(' ')).toMatch(/impact_tile_min_impact is 60 but the site's constant is 70.82/)
  })

  it('a clean table has no problems', () => {
    expect(t.thresholdProblems(good())).toEqual([])
  })

  it('loadThresholds throws a ThresholdError on a table that breaks the rules', () => {
    // A blank reason is refused by the table itself, so the loader's own rule is tested with a table that lacks the CHECK.
    const plain = new DatabaseSync(':memory:')
    plain.exec('CREATE TABLE guardrail_thresholds (check_name TEXT, scope TEXT, value REAL, reason TEXT, set_by TEXT, set_at TEXT, PRIMARY KEY (check_name, scope))')
    plain.prepare("INSERT INTO guardrail_thresholds VALUES ('agreement', 'global', 0.85, 'why', 'x', 'y')").run()
    plain.prepare("INSERT INTO guardrail_thresholds VALUES ('agreement', 'school_or_district', 0.7, '', 'x', 'y')").run()
    t.resetThresholdsForTesting()
    expect(() => t.loadThresholds(plain)).toThrow(t.ThresholdError)
  })
})
