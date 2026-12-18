// Item 10 (2026-10-27): the apply path's writes wait out a database lock; the retry gives up after its total.
import { describe, expect, it } from 'vitest'
import { APPLY_BUSY_TIMEOUT_MS, applyBusyTimeout, isLockedError, retryOnLock } from './lockRetry.js'

const locked = () => new Error('database is locked')

describe('retryOnLock', () => {
  it('returns the write value once the lock is gone, backing off between tries', () => {
    let calls = 0
    const slept: number[] = []
    const result = retryOnLock(() => {
      calls += 1
      if (calls < 3) throw locked()
      return 'done'
    }, { sleepMs: (ms) => slept.push(ms), now: () => 0 })
    expect(result).toBe('done')
    expect(calls).toBe(3)
    expect(slept).toEqual([100, 200])
  })

  it('gives up after the total and says how long it waited', () => {
    let clock = 0
    const sleeps: number[] = []
    expect(() => retryOnLock(() => { throw locked() }, {
      label: 'scraped_employer_cache upsert',
      totalMs: 10_000,
      now: () => clock,
      sleepMs: (ms) => { sleeps.push(ms); clock += ms },
    })).toThrow(/scraped_employer_cache upsert: still locked/)
    expect(Math.max(...sleeps)).toBeLessThanOrEqual(5_000)
    expect(sleeps.reduce((a, b) => a + b, 0)).toBeLessThanOrEqual(10_000)
  })

  it('throws any other error at once', () => {
    let calls = 0
    expect(() => retryOnLock(() => { calls += 1; throw new Error('no such table: x') }, { sleepMs: () => {}, now: () => 0 })).toThrow('no such table')
    expect(calls).toBe(1)
  })

  it('recognises the SQLite busy errors and no others', () => {
    expect(isLockedError(new Error('database is busy'))).toBe(true)
    expect(isLockedError(new Error('SQLITE_BUSY: database is locked'))).toBe(true)
    expect(isLockedError(new Error('UNIQUE constraint failed'))).toBe(false)
  })
})

describe('applyBusyTimeout', () => {
  it('sets the apply connection to a 60 second busy timeout', () => {
    const statements: string[] = []
    applyBusyTimeout((sql) => statements.push(sql))
    expect(statements).toEqual([`PRAGMA busy_timeout = ${APPLY_BUSY_TIMEOUT_MS}`])
    expect(APPLY_BUSY_TIMEOUT_MS).toBe(60000)
  })
})
