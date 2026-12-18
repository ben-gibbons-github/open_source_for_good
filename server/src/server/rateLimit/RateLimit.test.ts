import { describe, expect, it } from 'vitest'
import { clearSocketRateLimitState, consumeLeakyBucket, setSocketClientKey, sweepIdleBuckets } from './RateLimit.js'
import { SOCKET_RATE_LIMITS } from './config.js'

describe('socket rate limits follow the visitor (2026-10-06 security audit)', () => {
  const capacity = SOCKET_RATE_LIMITS['employers:search'].capacity

  const drain = (socketId: string) => {
    let allowed = 0
    while (consumeLeakyBucket(socketId, 'employers:search') && allowed < capacity + 5) allowed += 1
    return allowed
  }

  it("doesn't start a visitor's limits afresh when it reconnects", () => {
    setSocketClientKey('first', 'socket:203.0.113.7')
    expect(drain('first')).toBe(capacity)
    clearSocketRateLimitState('first')
    setSocketClientKey('second', 'socket:203.0.113.7')
    expect(consumeLeakyBucket('second', 'employers:search')).toBe(false)
  })

  it("keeps other visitors' limits apart, and forgets an idle visitor", () => {
    setSocketClientKey('other', 'socket:198.51.100.2')
    expect(consumeLeakyBucket('other', 'employers:search')).toBe(true)
    expect(sweepIdleBuckets('socket:', -1)).toBeGreaterThanOrEqual(2)
    expect(consumeLeakyBucket('second', 'employers:search')).toBe(true)
  })

  it('keys a socket with no known visitor by itself', () => {
    expect(drain('unregistered')).toBe(capacity)
    expect(consumeLeakyBucket('unregistered-2', 'employers:search')).toBe(true)
  })
})
