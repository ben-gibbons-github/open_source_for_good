import { DatabaseSync } from 'node:sqlite'
import { describe, expect, it } from 'vitest'
import type { VersionsDb } from './ScoringVersions.js'
import { CHECKER_HOLDS_FIX, checkerHoldsCheck } from './CheckerHolds.js'

function memory(): DatabaseSync {
  return new DatabaseSync(':memory:')
}

describe('checker holds guardrail (CheckerHolds.ts)', () => {
  it('passes when there is no checker_holds table (no hold has ever been placed)', () => {
    const db = memory()
    const check = checkerHoldsCheck(db as unknown as VersionsDb)
    expect(check.ok).toBe(true)
    expect(check.name).toBe('checker holds')
  })

  it('passes when every hold is cleared', () => {
    const db = memory()
    db.exec(`CREATE TABLE checker_holds (id INTEGER PRIMARY KEY, key TEXT, employer_name TEXT, held_by TEXT, reason TEXT,
      held_at_ms INTEGER, cleared_at_ms INTEGER)`)
    db.exec("INSERT INTO checker_holds VALUES (1, 'acme', 'Acme', 'spot-check', 'a wrong figure', 1000, 2000)")
    expect(checkerHoldsCheck(db as unknown as VersionsDb).ok).toBe(true)
  })

  it('fails with an open hold, naming the employer, who held it, why and since when, and the fix line', () => {
    const db = memory()
    db.exec(`CREATE TABLE checker_holds (id INTEGER PRIMARY KEY, key TEXT, employer_name TEXT, held_by TEXT, reason TEXT,
      held_at_ms INTEGER, cleared_at_ms INTEGER)`)
    db.exec("INSERT INTO checker_holds VALUES (7, 'acme', 'Acme Ltd', 'spot-check 2026-10-26', 'item 77 says something else', 1793058757213, NULL)")
    const check = checkerHoldsCheck(db as unknown as VersionsDb)
    expect(check.ok).toBe(false)
    expect(check.summary).toBe('1 open checker hold(s) on 1 employer(s).')
    expect(check.lines[0]).toContain('#7 acme (Acme Ltd): held by spot-check 2026-10-26 since 2026-10-26')
    expect(check.lines[0]).toContain('item 77 says something else')
    expect(check.fix).toBe(CHECKER_HOLDS_FIX)
    expect(check.fix).toContain('python3 python/checker_holds.py clear KEY --hold ID')
  })
})
