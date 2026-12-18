import { appendFileSync, existsSync, mkdirSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { Session } from 'node:inspector'
import { getHeapSpaceStatistics, getHeapStatistics } from 'node:v8'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Development-only profiling (2026-10-17, the owner: "optimize the server ... hangs & snags"). The live process can't be
// profiled through the inspector port while it runs under `tsx watch` (SIGUSR1 doesn't reach it), so:
//  - `touch server/cache/profile.request` records a CPU profile of the next PROFILE_SECONDS (env, default 30) to
//    server/cache/profiles/<time>.cpuprofile (open it in Chrome DevTools, or sum it with a script), and removes the request;
//  - event-loop stalls over STALL_LOG_MS are appended to server/cache/eventloop-stalls.log with what was running;
//  - `touch server/cache/heap.request` appends heap numbers to cache/heap-stats.log; `heap-sampling.request` (or
//    `heap-sampling-startup.request` before a start) writes a sampled profile of the allocations still alive after
//    HEAP_SAMPLE_SECONDS (default 600) to cache/profiles/<time>.heapprofile.
// Never in production.

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const CACHE_DIR = path.resolve(moduleDir, '../../cache')
const REQUEST = path.join(CACHE_DIR, 'profile.request')
const PROFILES = path.join(CACHE_DIR, 'profiles')
export const STALL_LOG = path.join(CACHE_DIR, 'eventloop-stalls.log')
const STALL_LOG_MS = 500

const enabled = () => process.env.NODE_ENV !== 'production' && process.env.DEV_PROFILER !== 'false'

const TIMING_LOG = path.join(CACHE_DIR, 'search-timings.log')

/** A search's section timings, one JSON line (development only), for reading without the server's terminal. */
export function logDevTiming(line: unknown): void {
  if (!enabled()) return
  try {
    appendFileSync(TIMING_LOG, `${new Date().toISOString()}\t${JSON.stringify(line)}\n`)
  } catch {
    // No log.
  }
}

export function logStall(ms: number, blame: string): void {
  if (!enabled() || ms < STALL_LOG_MS) return
  try {
    appendFileSync(STALL_LOG, `${new Date().toISOString()}\t${ms}\t${blame}\n`)
  } catch {
    // A full disk or a missing folder: no log.
  }
}

let running = false

function profileFor(seconds: number): void {
  running = true
  const session = new Session()
  session.connect()
  const done = (error?: unknown) => {
    running = false
    try { session.disconnect() } catch { /* already gone */ }
    if (error) console.warn('[DevProfiler] Profile failed:', error)
  }
  session.post('Profiler.enable', (enableError) => {
    if (enableError) return done(enableError)
    session.post('Profiler.setSamplingInterval', { interval: 1000 }, () => {
      session.post('Profiler.start', (startError) => {
        if (startError) return done(startError)
        console.log(`[DevProfiler] Profiling for ${seconds}s`)
        setTimeout(() => {
          session.post('Profiler.stop', (stopError, result) => {
            if (stopError) return done(stopError)
            try {
              mkdirSync(PROFILES, { recursive: true })
              const file = path.join(PROFILES, `${new Date().toISOString().replace(/[:.]/g, '-')}.cpuprofile`)
              writeFileSync(file, JSON.stringify(result.profile))
              console.log(`[DevProfiler] Wrote ${file}`)
            } catch (writeError) {
              return done(writeError)
            }
            done()
          })
        }, seconds * 1000).unref?.()
      })
    })
  })
}

const HEAP_STATS_REQUEST = path.join(CACHE_DIR, 'heap.request')
const HEAP_SAMPLING_REQUEST = path.join(CACHE_DIR, 'heap-sampling.request')
const HEAP_STATS_LOG = path.join(CACHE_DIR, 'heap-stats.log')
let sampling = false

/** One line of heap numbers (2026-10-17, the server optimizer, for the memory work): RSS, V8's heap and its spaces. */
function logHeapStats(): void {
  try {
    const mb = (bytes: number) => Math.round(bytes / 1048576)
    const memory = process.memoryUsage()
    const heap = getHeapStatistics()
    const spaces = Object.fromEntries(getHeapSpaceStatistics().map((space) => [space.space_name, { size: mb(space.space_size), used: mb(space.space_used_size) }]))
    appendFileSync(HEAP_STATS_LOG, `${new Date().toISOString()}\t${JSON.stringify({
      rssMb: mb(memory.rss), heapTotalMb: mb(memory.heapTotal), heapUsedMb: mb(memory.heapUsed), externalMb: mb(memory.external),
      arrayBuffersMb: mb(memory.arrayBuffers), heapLimitMb: mb(heap.heap_size_limit), mallocedMb: mb(heap.malloced_memory), spaces,
    })}\n`)
  } catch {
    // No log.
  }
}

/**
 * The allocations made in the next `seconds` that are still alive at its end, sampled by V8 (a .heapprofile in
 * cache/profiles, opened in Chrome DevTools' Memory tab): what start-up's caches and records hold, without a full heap
 * snapshot of a multi-gigabyte heap.
 */
function sampleHeapFor(seconds: number): void {
  sampling = true
  const session = new Session()
  session.connect()
  // Disconnected on a later turn, never from inside an inspector callback: from the callback of a collectGarbage reply
  // the session's teardown waited on a lock that collection still held, and the server hung for good (2026-10-17).
  const done = (error?: unknown) => {
    sampling = false
    setImmediate(() => {
      try { session.disconnect() } catch { /* already gone */ }
    })
    if (error) console.warn('[DevProfiler] Heap sampling failed:', error)
  }
  session.post('HeapProfiler.enable', (enableError) => {
    if (enableError) return done(enableError)
    session.post('HeapProfiler.startSampling', { samplingInterval: 65536 }, (startError) => {
      if (startError) return done(startError)
      console.log(`[DevProfiler] Sampling the heap for ${seconds}s`)
      setTimeout(() => {
        // A full collection first, so what's left is what's held (V8 here may wait long before collecting: a 32 GB limit).
        session.post('HeapProfiler.collectGarbage', () => setImmediate(() => session.post('HeapProfiler.stopSampling', (stopError, result) => {
          if (stopError) return done(stopError)
          try {
            mkdirSync(PROFILES, { recursive: true })
            writeFileSync(path.join(PROFILES, `${new Date().toISOString().replace(/[:.]/g, '-')}.heapprofile`), JSON.stringify(result.profile))
            logHeapStats()
          } catch (writeError) {
            return done(writeError)
          }
          done()
        })))
      }, seconds * 1000).unref?.()
    })
  })
}

/** Takes a request file if it's there (true), so only one poll acts on it. */
function takeRequest(file: string): boolean {
  if (!existsSync(file)) return false
  try {
    unlinkSync(file)
    return true
  } catch {
    return false
  }
}

/** Polls for the request file every 2 seconds (a stat: nothing measurable). A `profile-startup.request` file instead
 *  profiles the start itself (the first PROFILE_STARTUP_SECONDS, default 120), taken when the server starts. */
export function startDevProfiler(): void {
  if (!enabled()) return
  const startupRequest = path.join(CACHE_DIR, 'profile-startup.request')
  if (existsSync(startupRequest)) {
    try {
      unlinkSync(startupRequest)
      profileFor(Math.max(5, Math.min(600, Number(process.env.PROFILE_STARTUP_SECONDS ?? 120))))
    } catch {
      // Someone else took it.
    }
  }
  // `touch cache/heap-sampling-startup.request`: the live allocations of the start's first HEAP_SAMPLE_SECONDS (default 600).
  if (takeRequest(path.join(CACHE_DIR, 'heap-sampling-startup.request'))) sampleHeapFor(Math.max(10, Math.min(3600, Number(process.env.HEAP_SAMPLE_SECONDS ?? 600))))
  const heapTimer = setInterval(() => {
    // `touch cache/heap.request`: a line in cache/heap-stats.log; `heap-sampling.request`: a sampled heap profile.
    if (takeRequest(HEAP_STATS_REQUEST)) logHeapStats()
    if (!sampling && takeRequest(HEAP_SAMPLING_REQUEST)) sampleHeapFor(Math.max(10, Math.min(3600, Number(process.env.HEAP_SAMPLE_SECONDS ?? 600))))
  }, 2000)
  heapTimer.unref?.()
  const timer = setInterval(() => {
    if (running || !existsSync(REQUEST)) return
    try {
      statSync(REQUEST)
      unlinkSync(REQUEST)
    } catch {
      return
    }
    profileFor(Math.max(5, Math.min(300, Number(process.env.PROFILE_SECONDS ?? 30))))
  }, 2000)
  timer.unref?.()
}
