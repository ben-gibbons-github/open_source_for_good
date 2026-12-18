import 'dotenv/config'
import './database/serverProcess.js'

import { existsSync } from 'node:fs'
import path from 'node:path'
import cors from 'cors'
import express from 'express'
import compression from 'compression'
import { createServer } from 'http'
import { Server } from 'socket.io'

import type { ScrapedJob } from './scraping/core/ScrapedJob.js'
import type { ScrapeLoadDebugStats } from './scraping/core/ScrapeDebugTelemetry.js'
import SearchMain from './searching/searchMain/SearchMain.js'
import { Top100Search } from './searching/Top100Search.js'
import SearchEmployers from './searching/searchEmployers/SearchEmployers.js'
import SearchCompanyJobs from './searching/searchEmployers/SearchCompanyJobs.js'
import type { TagCloudEntry } from './server/TagCloud.js'
import type { ServerDebugCoverageStats } from './utils/debugStats/DebugStats.js'
import { computeServerDebugCoverageStats, summarizeJobCorpus, withLiveCacheIoSummary } from './utils/debugStats/DebugStats.js'
import { startMemoryHeartbeat } from './server/MemoryHeartbeat.js'
import { registerGracefulShutdownHandlers } from './server/GracefulShutdown.js'
import { runStartupLogic } from './server/StartupLogic.js'
import { registerSearchApi } from './server/api/searchApi.js'
import { registerSiteInfoApi } from './server/api/siteInfoApi.js'
import { registerReportsApi } from './server/api/reportsApi.js'
import { registerIOModule } from './server/iomodule/IOModule.js'
import { onBackgroundGeocodeComplete } from './utils/BackgroundGeocode.js'
import { SEARCH_INDEX_FILE } from './searchIndex/searchIndexPaths.js'
import { getIndexCorpusSummary, getIndexCoverageStats, getIndexTagCloud, isIndexServing } from './searchIndex/indexServer.js'
import { isSalaryEstimatesEnabled } from './salary/SalaryEstimates.js'
import { getSalaryEstimator } from './salary/SalaryEstimator.js'
import { fillLegalTexts, warmRedFlags } from './searching/scorecard/RedFlagHiding.js'
import { exitOnScoringVersionMismatch } from './searching/scorecard/ScoringVersions.js'
import { refuseLaunchWithoutLegalChecks } from './searching/scorecard/LegalChecks.js'
import { refuseLaunchOnSafetyFailure } from './searching/scorecard/SafetyGuardrails.js'
import { refuseLaunchWithoutAccuracy } from './searching/scorecard/AccuracyGuardrails.js'
import { refuseLaunchOnConfigFailure } from './searching/scorecard/ConfigGuardrails.js'
import { refuseLaunchOnRebalance } from './searching/scorecard/RebalanceGuardrails.js'
import { registerLegalCheckApi } from './searching/scorecard/legalCheckApi.js'
import { isOverrideMode } from './searching/scorecard/OverrideMode.js'
import { isLlmBatchAsyncEnabled } from './llms/LlmBatchRequestStore.js'

const IS_PRODUCTION = process.env.NODE_ENV === 'production'
const SEARCH_DEBUG_ENABLED = process.env.SEARCH_DEBUG_ENABLED === 'true'
const AUDIT_ENABLED = process.env.AUDIT_ENABLED === 'true'
const HAYSTACK_WARMUP_ENABLED = process.env.HAYSTACK_WARMUP_ENABLED === 'true'
const SHUTDOWN_TIMEOUT_MS = Math.max(1000, Number(process.env.SHUTDOWN_TIMEOUT_MS ?? 10000))
const MEMORY_HEARTBEAT_MS = 5000

// Global job list
let JOBS: ScrapedJob[] = []
let SCRAPE_LOAD_DEBUG_STATS: ScrapeLoadDebugStats | null = null
let DEBUG_COVERAGE_STATS: ServerDebugCoverageStats | null = null
const searchMain = new SearchMain()
const top100Search = new Top100Search(searchMain)
const searchEmployers = new SearchEmployers()
const searchCompanyJobs = new SearchCompanyJobs()

// Coverage walks the whole pool (~4s at 4.5M jobs) and every socket connection asks for it,
// so a result is reused for a minute unless the pool itself was replaced.
const DEBUG_COVERAGE_REUSE_MS = 60_000
let debugCoverageCache: { jobs: ScrapedJob[]; loadStats: ScrapeLoadDebugStats; computedAtMs: number; value: ServerDebugCoverageStats } | null = null

// SEARCH_BACKEND=index keeps no job pool: counts come from the index's last maintenance pass.
function corpusSummary() {
  return isIndexServing() ? getIndexCorpusSummary() : summarizeJobCorpus(JOBS)
}

function recomputeDebugCoverageStats(force = false): ServerDebugCoverageStats | null {
  if (isIndexServing()) {
    return SEARCH_DEBUG_ENABLED ? getIndexCoverageStats() : null
  }
  if (!SEARCH_DEBUG_ENABLED || SCRAPE_LOAD_DEBUG_STATS === null || JOBS.length === 0) {
    return null
  }

  const cached = debugCoverageCache
  if (!force && cached && cached.jobs === JOBS && cached.loadStats === SCRAPE_LOAD_DEBUG_STATS
    && Date.now() - cached.computedAtMs < DEBUG_COVERAGE_REUSE_MS) {
    return cached.value
  }
  const value = computeServerDebugCoverageStats(JOBS, SCRAPE_LOAD_DEBUG_STATS)
  debugCoverageCache = { jobs: JOBS, loadStats: SCRAPE_LOAD_DEBUG_STATS, computedAtMs: Date.now(), value }
  return value
}

// ─── Tag cloud ───────────────────────────────────────────────────────────────

let cachedTagCloud: TagCloudEntry[] = []

setImmediate(() => { void (async () => {
  // The owner, 2026-10-24 ("Strict now"): the dev server doesn't run on a mix of pipeline versions. Checked here, before
  // scraping starts, on the pipeline versions (stamped again from the batch items and the hand answers' census versions);
  // the weights after the re-score below. Never on the live site.
  if (!IS_PRODUCTION) {
    if (isOverrideMode()) {
      // npm run override (OverrideMode.ts): the checks below warn instead of stopping the server
      const bar = '!'.repeat(100)
      console.warn(`\n${bar}\n[Override] OVERRIDE MODE (npm run override): the dev-start checks warn instead of stopping the server, and only\n`
        + '[Override] employers scored by the current pipeline are shown. Each failing check is printed below and on the page\'s red banner.\n'
        + `${bar}\n`)
    }
    // (The pipeline-version stamping and the legal-check stamping wrote to the employer table: the server never records
    // there now, so `npm run scoring-versions -- apply` does them with the server down.)
    exitOnScoringVersionMismatch('at start', ['pipeline'])
  }
  try {
    const startup = await runStartupLogic({
      searchMain,
      top100Search,
      searchDebugEnabled: SEARCH_DEBUG_ENABLED,
      haystackWarmupEnabled: HAYSTACK_WARMUP_ENABLED,
      getScrapeLoadDebugStats: () => SCRAPE_LOAD_DEBUG_STATS,
      onIndexMaintained: () => {
        const debugCoverage = recomputeDebugCoverageStats()
        if (debugCoverage) {
          DEBUG_COVERAGE_STATS = debugCoverage
        }
        io.emit('server:config', {
          ...corpusSummary(),
          searchDebugEnabled: SEARCH_DEBUG_ENABLED,
          ...(debugCoverage ? { debugCoverage: withLiveCacheIoSummary(debugCoverage) } : {}),
        })
      },
      onScrapeProgress: ({ jobs, scrapeLoadDebugStats }) => {
        JOBS = jobs
        SCRAPE_LOAD_DEBUG_STATS = scrapeLoadDebugStats
        const corpusSummary = isIndexServing() ? getIndexCorpusSummary() : summarizeJobCorpus(jobs)
        const debugCoverage = !SEARCH_DEBUG_ENABLED
          ? undefined
          : isIndexServing()
            ? getIndexCoverageStats() ?? undefined
            : computeServerDebugCoverageStats(jobs, scrapeLoadDebugStats)
        if (debugCoverage) {
          DEBUG_COVERAGE_STATS = debugCoverage
        }
        io.emit('server:config', {
          ...corpusSummary,
          searchDebugEnabled: SEARCH_DEBUG_ENABLED,
          ...(debugCoverage ? { debugCoverage: withLiveCacheIoSummary(debugCoverage) } : {}),
        })
      },
    })
    JOBS = startup.jobs
    SCRAPE_LOAD_DEBUG_STATS = startup.scrapeLoadDebugStats
    DEBUG_COVERAGE_STATS = startup.debugCoverageStats ?? recomputeDebugCoverageStats()
    cachedTagCloud = startup.cachedTagCloud
  } catch (err) {
    console.error('Failed to scrape jobs on startup:', err)
  }
  })() })

const PORT = Number(process.env.PORT) || 4200
const CLIENT_ORIGIN = process.env.CLIENT_ORIGIN || 'http://localhost:3210'
const CLIENT_DIST_DIR = process.env.CLIENT_DIST_DIR || path.resolve(process.cwd(), '../client/dist')

const app = express()
// Pages, scripts and API answers gzipped over 1 KB (2026-10-06, first page load: the main script went out at 1.4 MB, 0.4
// gzipped). Not on Fly: its proxy already sends them brotli-compressed (smaller), and passes on what's already compressed.
if (!process.env.FLY_APP_NAME) app.use(compression({ threshold: 1024 }))

// Headers every response carries (2026-10-06 security audit): no framing by other sites (clickjacking), no guessing a
// file's type, and the referrer sources see stays our address alone (they're credited by it; see SitePages' Sources).
app.disable('x-powered-by')
app.use((_req, res, next) => {
  res.setHeader('X-Frame-Options', 'DENY')
  res.setHeader('Content-Security-Policy', "frame-ancestors 'none'")
  res.setHeader('X-Content-Type-Options', 'nosniff')
  res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin')
  if (IS_PRODUCTION) res.setHeader('Strict-Transport-Security', 'max-age=31536000')
  next()
})
app.use(cors({ origin: CLIENT_ORIGIN }))
app.use(express.json({ limit: '1mb' }))

app.get('/api/hello', (_req, res) => {
  res.json({ ok: true })
})

// Dev only: the legal double check's summary for the unmissable popover (LegalChecks.ts); the release server has no such route.
if (!IS_PRODUCTION) registerLegalCheckApi(app)
registerSiteInfoApi(app)
registerReportsApi(app)

registerSearchApi({
  app,
  searchMain,
  getJobs: () => JOBS,
  searchDebugEnabled: SEARCH_DEBUG_ENABLED,
})

if (existsSync(CLIENT_DIST_DIR)) {
  app.use(express.static(CLIENT_DIST_DIR))

  app.get(/^(?!\/api|\/socket\.io).*/, (_req, res) => {
    res.sendFile(path.join(CLIENT_DIST_DIR, 'index.html'))
  })
}

const httpServer = createServer(app)

const io = new Server(httpServer, {
  cors: {
    origin: CLIENT_ORIGIN,
  },
  // A page of results is ~1-2 MB of JSON, which deflate shrinks several times over (2026-10-06, first search time).
  perMessageDeflate: { threshold: 1024 },
})

onBackgroundGeocodeComplete(() => {
  // With SEARCH_BACKEND=index the index maintenance pass refreshes coverage after geocoding.
  if (isIndexServing()) {
    return
  }
  const liveCoverage = recomputeDebugCoverageStats(true)
  if (!liveCoverage) {
    return
  }

  DEBUG_COVERAGE_STATS = liveCoverage
  io.emit('server:debugCoverage', withLiveCacheIoSummary(liveCoverage))
  console.log(
    `[DebugCoverage] Refreshed after background geocode: geocoded=${liveCoverage.geocodedCount}/${JOBS.length} (${liveCoverage.geocodedPct}%)`,
  )
})

// Open the search index if one has been built, so it follows employer AI scores from the start
// (with the in-memory pool it is only kept current; SEARCH_BACKEND=index serves from it).
if (existsSync(SEARCH_INDEX_FILE)) {
  void import('./searchIndex/searchIndexRuntime.js')
    .then((searchIndex) => {
      searchIndex.getSearchIndex()
    })
    .catch((error) => console.warn('[SearchIndex] Could not open the search index at startup:', error))
}

registerIOModule({
  io,
  searchMain,
  top100Search,
  searchEmployers,
  searchCompanyJobs,
  getJobs: () => JOBS,
  getScrapeLoadDebugStats: () => SCRAPE_LOAD_DEBUG_STATS,
  getDebugCoverageStats: () => recomputeDebugCoverageStats() ?? DEBUG_COVERAGE_STATS,
  getCachedTagCloud: () => (isIndexServing() ? getIndexTagCloud() : cachedTagCloud),
  searchDebugEnabled: SEARCH_DEBUG_ENABLED,
  auditEnabled: AUDIT_ENABLED,
  isProduction: IS_PRODUCTION,
})

// The release server does not launch while an employer lacks a legal double check on or after its evidence score date
// (the owner, 2026-10-25; LegalChecks.ts). Dev never stops for it.
refuseLaunchWithoutLegalChecks()
// Guardrails batch 2 (SafetyGuardrails.ts): the release server also refuses on unresolved renames, unlocked hide rules and a dirty image.
refuseLaunchOnSafetyFailure()
// Guardrails batch 1 (AccuracyGuardrails.ts): and on citations to missing items, figures off their levels, implausible people-helped counts, inconsistent grave marks, summaries that name a person or narrate the scoring.
refuseLaunchWithoutAccuracy()
// Guardrails batch 3 (ConfigGuardrails.ts, MedalPurityGuardrails.ts): and on medal-purity failures (one baseline, medals in order, unique type weights, no worthless or one-medal questions, no accusatory or short wording, numbers that disagree), broken live-config invariants and config files with the wrong shape or version stamps.
refuseLaunchOnConfigFailure()
// Batch 5 (RebalanceGuardrails.ts, 2026-10-26): and on the re-balance records (the medal re-balance on an aligned pool, then the user-facing one after and against it).
refuseLaunchOnRebalance()

httpServer.listen(PORT, '0.0.0.0', () => {
  console.log(`Server running on http://localhost:${PORT}`)
})

// Batch mode: answers the batch notebook brings back from Google are applied to the employer records.
// The owner, 2026-11-03: the server never records to the employer database (employerWriteGuard.ts). Applying batch answers is
// `npm run scoring-versions -- apply`'s job; the server's own polling applied them into refused writes (marking them applied
// while the employer record kept its old scorecard) and blocked searches for tens of seconds moving jobs in the search index.
if (isLlmBatchAsyncEnabled()) console.log('[AiBatch] This server does not apply batch answers (it never records to the employer database); `cd server && npm run scoring-versions -- apply` does.')
// The salary estimator's title index takes a second or so to build: done a little after start-up, not on a first search.
if (isSalaryEstimatesEnabled()) setTimeout(() => { getSalaryEstimator() }, 20_000).unref()
// Employer scorecards scored before the scoring last changed: scored again from their stored answers (free).
// First, scorecards saved before 9.2.4 keep their cited legal item's longer text, which the hide rule reads (RedFlagHiding.ts).
setTimeout(() => {
  fillLegalTexts()
    .catch((error) => console.warn('[RedFlagHiding] Keeping the cited legal texts failed:', error))
    // (No re-score here: it records scorecards, which the server never does now; `scoring-versions -- apply` re-scores them.)
    .catch((error) => console.warn('[SearchCompanyAiUnified] Re-scoring stored scorecards failed:', error))
    // Dev mode: every stored scorecard on the current pipeline AND weights versions, or the server stops (ScoringVersions.ts).
    .then(() => exitOnScoringVersionMismatch('after the re-score'))
    // Dev mode, the owner's guardrails of 2026-10-25 (DevGuardrails.ts, guardrails.md): a reader grade for every scored employer,
    // one question set and one set of weights per category, only the current answer options, one writing technique, the grade
    // export sorted, no gap in the scoring order, the combined-score formula locked; or the server stops.
    .then(() => console.log('[Guardrails] The green checks are not run here (their report blocked searches for minutes): `cd server && npm run green` runs them apart from the server and the banner reads its result (green/green.check.ts).'))
    // Then each employer's red flags, a few at a time, so searches don't stop to read them (RedFlagHiding.warmRedFlags).
    .then(() => warmRedFlags())
    .catch((error) => console.warn('[RedFlagHiding] Reading the red flags ahead failed:', error))
}, 30_000).unref()

const memoryHeartbeat = startMemoryHeartbeat(() => JOBS, MEMORY_HEARTBEAT_MS)

registerGracefulShutdownHandlers({
  io,
  httpServer,
  memoryHeartbeat,
  shutdownTimeoutMs: SHUTDOWN_TIMEOUT_MS,
})
