import { DatabaseSync } from 'node:sqlite'
import { describe, expect, it, beforeEach } from 'vitest'
import { guardEmployerWrites, isEmployerWrite, refusedEmployerWrites, resetRefusedEmployerWritesForTesting } from './employerWriteGuard.js'

describe('employer write guard', () => {
  beforeEach(() => resetRefusedEmployerWritesForTesting())

  it('recognises writes to the employer table only', () => {
    expect(isEmployerWrite('INSERT INTO scraped_employer_cache(a) VALUES (1)')).toBe(true)
    expect(isEmployerWrite('INSERT OR REPLACE INTO scraped_employer_cache(a) VALUES (1)')).toBe(true)
    expect(isEmployerWrite('UPDATE scraped_employer_cache SET a = 1')).toBe(true)
    expect(isEmployerWrite('DELETE FROM scraped_employer_cache WHERE a = 1')).toBe(true)
    expect(isEmployerWrite('SELECT * FROM scraped_employer_cache')).toBe(false)
    expect(isEmployerWrite('UPDATE other SET a = 1')).toBe(false)
    expect(isEmployerWrite('ALTER TABLE scraped_employer_cache ADD COLUMN b TEXT')).toBe(false)
  })

  it('turns employer writes into counted no-ops and leaves other writes alone', () => {
    const db = guardEmployerWrites(new DatabaseSync(':memory:'))
    db.exec('CREATE TABLE scraped_employer_cache (employer_key TEXT, ai_score REAL); CREATE TABLE other (x INTEGER)')
    expect(db.prepare('INSERT INTO scraped_employer_cache VALUES (?, ?)').run('a', 5)).toEqual({ changes: 0, lastInsertRowid: 0 })
    db.prepare('INSERT INTO other VALUES (1)').run()
    expect((db.prepare('SELECT count(*) AS n FROM scraped_employer_cache').get() as { n: number }).n).toBe(0)
    expect((db.prepare('SELECT count(*) AS n FROM other').get() as { n: number }).n).toBe(1)
    expect(refusedEmployerWrites()[0].count).toBe(1)
    expect(() => db.exec("UPDATE scraped_employer_cache SET ai_score = 1")).toThrow(/does not record/)
    db.exec('ALTER TABLE scraped_employer_cache ADD COLUMN extra TEXT')
  })
})
