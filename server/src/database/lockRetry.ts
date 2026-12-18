/**
 * Database contention (the owner's approval, 2026-10-27, item 10): the writes of the server's apply path wait out a lock.
 *
 *   - applyBusyTimeout(exec): the apply path's connection waits 60 s for a lock (PRAGMA busy_timeout = 60000), against the
 *     server's 5 s, so a scoring or review writer in another process does not fail the apply pass.
 *   - retryOnLock(write): one retry loop around a failing write. A "database is locked" / SQLITE_BUSY error is retried with
 *     backoff from 100 ms doubling to 5 s, until 5 minutes have passed in all; any other error is thrown at once.
 *
 * The Python writers have the same rule (python/sqlite_retry.py). Tests: lockRetry.test.ts.
 */

export const APPLY_BUSY_TIMEOUT_MS = 60_000
export const LOCK_RETRY_TOTAL_MS = 5 * 60_000
const BACKOFF_START_MS = 100
const BACKOFF_CAP_MS = 5_000

export interface RetryOptions {
  label?: string
  totalMs?: number
  now?: () => number
  sleepMs?: (ms: number) => void
}

export function isLockedError(error: unknown): boolean {
  const text = error instanceof Error ? `${error.message} ${(error as { code?: string }).code ?? ''}` : String(error)
  return /database is locked|database is busy|SQLITE_BUSY/i.test(text)
}

/** A synchronous sleep (the apply pass is synchronous; Atomics.wait blocks this thread only). */
export function sleepSync(ms: number): void {
  if (ms <= 0) return
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms)
}

/** Runs WRITE; while it fails with a lock error, waits and runs it again, until the total has passed. Returns WRITE's value. */
export function retryOnLock<T>(write: () => T, options: RetryOptions = {}): T {
  const total = options.totalMs ?? LOCK_RETRY_TOTAL_MS
  const now = options.now ?? Date.now
  const sleep = options.sleepMs ?? sleepSync
  const label = options.label ?? 'write'
  const start = now()
  let delay = BACKOFF_START_MS
  let tries = 0
  for (;;) {
    try {
      return write()
    } catch (error) {
      if (!isLockedError(error)) throw error
      tries += 1
      const waited = now() - start
      if (waited >= total) {
        throw new Error(`${label}: still locked after ${Math.round(waited / 1000)} s and ${tries} tries: ${(error as Error).message}`)
      }
      sleep(Math.min(delay, BACKOFF_CAP_MS, total - waited))
      delay = Math.min(delay * 2, BACKOFF_CAP_MS)
    }
  }
}

/** Sets the busy timeout of a connection through its exec (the apply path's connection). */
export function applyBusyTimeout(exec: (sql: string) => unknown): void {
  exec(`PRAGMA busy_timeout = ${APPLY_BUSY_TIMEOUT_MS}`)
}
