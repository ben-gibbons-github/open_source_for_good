import {
  clearEmployerAiFailure,
  readAllEmployerAiFailures,
  recordEmployerAiFailure,
} from '../database/CacheDatabase.js'

/**
 * Some employers never get a usable AI answer: the model can't identify the
 * company ("Commercial", "Anonymous Employer", "RET") or answers in prose. With no
 * data saved they were queued again on every restart, usually with a different
 * representative job, so each attempt was a new paid call. After
 * EMPLOYER_AI_MAX_FAILED_ATTEMPTS unusable answers an employer is skipped until
 * EMPLOYER_AI_FAILURE_COOLDOWN_DAYS have passed since its last attempt.
 * Transient failures (network, 429, 5xx) don't count.
 */
const DAY_MS = 24 * 60 * 60 * 1000

let failures: Map<string, { attempts: number; lastAttemptMs: number }> | null = null

function getFailures(): Map<string, { attempts: number; lastAttemptMs: number }> {
  if (!failures) {
    failures = new Map(readAllEmployerAiFailures().map((row) => [row.employerKey, row]))
  }
  return failures
}

function getMaxFailedAttempts(): number {
  const value = Number(process.env.EMPLOYER_AI_MAX_FAILED_ATTEMPTS ?? 2)
  return Number.isFinite(value) && value > 0 ? value : 2
}

function getCooldownMs(): number {
  const value = Number(process.env.EMPLOYER_AI_FAILURE_COOLDOWN_DAYS ?? 30)
  return (Number.isFinite(value) && value >= 0 ? value : 30) * DAY_MS
}

export function isEmployerAiBackedOff(employerKey: string, nowMs = Date.now()): boolean {
  const failure = getFailures().get(String(employerKey ?? '').trim())
  return Boolean(failure)
    && failure!.attempts >= getMaxFailedAttempts()
    && nowMs - failure!.lastAttemptMs < getCooldownMs()
}

export function noteEmployerAiUnusableAnswer(employerKey: string, error: string): void {
  const key = String(employerKey ?? '').trim()
  if (!key) return
  const row = recordEmployerAiFailure(key, error)
  getFailures().set(key, { attempts: row.attempts, lastAttemptMs: row.lastAttemptMs })
}

/** The model said it can't tell which employer this is: no retry until the cooldown has passed. */
export function noteEmployerAiUnidentified(employerKey: string): void {
  const key = String(employerKey ?? '').trim()
  if (!key) return
  let row = recordEmployerAiFailure(key, 'employer could not be identified')
  while (row.attempts < getMaxFailedAttempts()) row = recordEmployerAiFailure(key, 'employer could not be identified')
  getFailures().set(key, { attempts: row.attempts, lastAttemptMs: row.lastAttemptMs })
}

export function noteEmployerAiSuccess(employerKey: string): void {
  const key = String(employerKey ?? '').trim()
  if (!key || !getFailures().has(key)) return
  clearEmployerAiFailure(key)
  getFailures().delete(key)
}
