import { describe, expect, it } from 'vitest'
import { SENTINEL_CHECK_NAME, sentinelCheckFrom } from './SentinelGuardrail.js'

const HOUR = 3600 * 1000
const NOW = 1_800_000_000_000

function file(overrides: Record<string, unknown>): string {
  return JSON.stringify({ time: '2026-10-27T05:00:00Z', time_ms: NOW - 10 * 60 * 1000, agents_recent: false, critical: [], alerts: [],
    stopped: false, checks: [], ...overrides })
}

describe('sentinel guardrail (SentinelGuardrail.ts)', () => {
  it('fails when the sentinel has never run here, with the command that runs it', () => {
    const check = sentinelCheckFrom(null, NOW, HOUR)
    expect(check.name).toBe(SENTINEL_CHECK_NAME)
    expect(check.ok).toBe(false)
    expect(check.fix).toContain('sentinel.py check')
  })

  it('fails on a file that does not parse', () => {
    expect(sentinelCheckFrom('{not json', NOW, HOUR).ok).toBe(false)
  })

  it('passes a fresh run with no critical alert, even with ordinary alerts', () => {
    const check = sentinelCheckFrom(file({ alerts: ['checker_holds_open'], checks: [{ name: 'checker_holds_open', severity: 'alert', ok: false, detail: '3 open' }] }), NOW, HOUR)
    expect(check.ok).toBe(true)
    expect(check.lines.join(' ')).toContain('checker_holds_open')
  })

  it('fails on any critical alert, naming it', () => {
    const check = sentinelCheckFrom(file({ critical: ['receipts_after_cutover'], checks: [{ name: 'receipts_after_cutover', severity: 'critical', ok: false, detail: '1 hand answer' }] }), NOW, HOUR)
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('receipts_after_cutover')
    expect(check.lines[0]).toContain('1 hand answer')
  })

  it('fails a stale file while agents ran, and passes it when no agent ran', () => {
    const old = NOW - 2 * HOUR
    expect(sentinelCheckFrom(file({ time_ms: old, agents_recent: true }), NOW, HOUR).ok).toBe(false)
    expect(sentinelCheckFrom(file({ time_ms: old, agents_recent: false }), NOW, HOUR).ok).toBe(true)
  })
})
