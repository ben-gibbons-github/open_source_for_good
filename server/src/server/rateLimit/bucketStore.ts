import type { LeakyBucketState, RateLimitEventName } from './types.js'

const socketBucketStore = new Map<string, Map<RateLimitEventName, LeakyBucketState>>()
// The visitor each socket belongs to (its IP address), so a visitor's limits hold across reconnections: keyed by socket
// alone, a script that reconnected got fresh buckets each time (2026-10-06 security audit). Kept in memory only.
const socketClientKeys = new Map<string, string>()

export function setSocketClientKey(socketId: string, clientKey: string): void {
  socketClientKeys.set(socketId, clientKey)
}

/** The key a socket's buckets are kept under: its visitor's, else the socket's own. */
export function bucketKeyFor(socketId: string): string {
  return socketClientKeys.get(socketId) ?? socketId
}

export function getSocketBuckets(socketId: string): Map<RateLimitEventName, LeakyBucketState> {
  const existing = socketBucketStore.get(socketId)
  if (existing) {
    return existing
  }

  const created = new Map<RateLimitEventName, LeakyBucketState>()
  socketBucketStore.set(socketId, created)
  return created
}

/** A closed socket's own buckets go; its visitor's stay until idle (sweepIdleBuckets), so reconnecting doesn't reset them. */
export function clearSocketRateLimitState(socketId: string): void {
  socketClientKeys.delete(socketId)
  socketBucketStore.delete(socketId)
}

export function sweepIdleBuckets(keyPrefix: string, idleMs: number): number {
  const nowMs = Date.now()
  let deleted = 0

  for (const [key, buckets] of socketBucketStore) {
    if (!key.startsWith(keyPrefix)) {
      continue
    }

    const newestUpdateMs = Math.max(...Array.from(buckets.values(), (bucket) => bucket.lastUpdatedAtMs))
    if (nowMs - newestUpdateMs > idleMs) {
      socketBucketStore.delete(key)
      deleted += 1
    }
  }

  return deleted
}
