import { existsSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';

import { getScraperComponentNames, scrapeJobsMain } from '../../scraping/core/main/ScrapeJobMain.js';
import { shouldScrapeInCurrentEnv } from '../../scraping/core/main/scrapeRuntime.js';
import { msUntilNextScrapePass, recordScrapePassStart, repeatScrapePasses, scrapePassIntervalMs, scrapePassPauseMs } from './repeatScrapePasses.js';
import { buildScrapeLoadDebugStats } from '../../scraping/core/ScrapeDebugTelemetry.js';
import { backfillClosedJobs, purgeDisallowedJobs } from '../../scraping/db/SourcePurge.js';
import { backfillBelowMinimumPay } from '../../salary/MinimumWageBackfill.js';
import { renameStoredEmployerJobs, startEmployerRenamesWatch } from '../../scraping/core/EmployerRenames.js';
import { startMiddlemenWatch, unlinkStoredMiddlemanJobs } from '../../scraping/core/MiddlemanEmployers.js';
import { startPageSignalsCheck } from '../../scraping/core/pageSignals/PageSignalsCheck.js';
import { startSummaryLinkCheck } from '../../searching/scorecard/SummaryLinkCheck.js';
import { startNavFeedSync } from '../../scraping/aggregators/NavFeedSync.js';
import { getIndexCoverageStats, getIndexTagCloud, runIndexMaintenance, startIndexServer } from '../../searchIndex/indexServer.js';
import { getSearchSuggestionCount, rebuildSearchSuggestions } from '../../searching/searchSuggestions/SearchSuggestion.js';
import { sortJobsByCompanyQuality } from '../../searching/SearchUtils.js';
import { warmLlmAnswerCache } from '../../llms/LLMCache.js';
import { warmLocationSearchCache } from '../../searching/locationSearch/LocationSearchCache.js';
import { getCacheSize as getLocationLatLonCacheSize, initializeCache as initializeLocationLatLonCache } from '../../utils/NameToLonLatCache.js';
import { buildTagCloud } from '../TagCloud.js';
import type { TagCloudEntry } from '../TagCloud.js';
import { computeServerDebugCoverageStats } from '../../utils/debugStats/DebugStats.js';
import { startEventLoopLagMonitor } from '../../utils/EventLoopLagMonsitor.js';
import { startDevProfiler } from '../../utils/DevProfiler.js';
import { logQualityExtremes } from './logQualityExtremes.js';
import { startTimer } from './startTimer.js';
import { warmHaystackAsync } from './warmHaystackAsync.js';
import type { RunStartupLogicOptions, StartupLogicResult } from './types.js';

export async function runStartupLogic(options: RunStartupLogicOptions): Promise<StartupLogicResult> {
  const {
    searchMain,
    top100Search,
    searchDebugEnabled,
    haystackWarmupEnabled,
    onScrapeProgress,
  } = options;

  startEventLoopLagMonitor();
  startDevProfiler();

  const cacheDir = path.resolve(import.meta.dirname, '../../../cache');
  if (existsSync(cacheDir)) {
    const files = readdirSync(cacheDir);
    const totalBytes = files.reduce((sum, fileName) => {
      try {
        return sum + statSync(path.join(cacheDir, fileName)).size;
      } catch {
        return sum;
      }
    }, 0);
    console.log(`[Cache] ${cacheDir} — ${files.length} file(s), ${(totalBytes / 1_048_576).toFixed(1)} MB`);
  } else {
    console.warn(`[Cache] Directory not found: ${cacheDir}`);
  }

  const sideEffectLoads = await Promise.all([
    import('../../scraping/core/ScrapedEmployerCache.js'),
  ]);

  const llmRows = await warmLlmAnswerCache();
  const locationSearchQueries = await warmLocationSearchCache();
  await initializeLocationLatLonCache();

  const scrapedEmployerCacheModule = sideEffectLoads[0] as { default?: { size?: number } };
  const scrapedEmployerCount = Number(scrapedEmployerCacheModule.default?.size ?? 0);
  const locationLatLonCount = getLocationLatLonCacheSize();

  console.log(
    `[Startup] Cache warmup complete -> ` +
    `llm_answer_cache=${llmRows} | ` +
    `location_search_cache(queries)=${locationSearchQueries} | ` +
    `location_latlon_cache=${locationLatLonCount} | ` +
    `scraped_employer_cache=${scrapedEmployerCount}`,
  );

  const serveFromIndex = startIndexServer({
    searchDebugEnabled,
    getScrapeLoadDebugStats: () => options.getScrapeLoadDebugStats?.() ?? null,
    onMaintained: () => {
      searchMain.clearCache();
      top100Search.clearCache();
      void top100Search.refresh([]).catch((error) => console.error('[Startup] Default search refresh failed:', error));
      options.onIndexMaintained?.();
    },
  }, getScraperComponentNames());
  // Jobs we may not keep (blocked sources, see SourceCompliance.ts) go before anything reads them.
  await purgeDisallowedJobs().catch((error) => console.error('[Startup] Removing disallowed jobs failed:', error));
  // Employers sharing a name with another organisation are named apart (data/employer-renames.txt): the stored jobs too, once per change.
  await renameStoredEmployerJobs().catch((error) => console.error('[Startup] Renaming employers failed:', error));
  startEmployerRenamesWatch();
  // Jobs a job board or staffing agency passed on are filed under the employer the ad names (data/middlemen.txt), once per
  // change: in the background, as the first pass moves several hundred thousand jobs.
  void unlinkStoredMiddlemanJobs().catch((error) => console.error('[Startup] Unlinking middlemen failed:', error));
  startMiddlemenWatch();
  // Jobs whose pages were found gone before page checks marked closed postings: marked once, in the background.
  void backfillClosedJobs().catch((error) => console.error('[Startup] Marking closed jobs failed:', error));
  // Full-time jobs whose posted pay is far below their country's minimum wage are hidden (MinimumWage.ts): the jobs stored
  // before the rule are marked once, in the background.
  void backfillBelowMinimumPay().catch((error) => console.error('[Startup] Marking jobs hidden for their pay failed:', error));
  // Then, in the background, each job's page is read for noindex, Content-Signal and employer terms,
  // and NAV's ads are kept current as its terms require.
  startPageSignalsCheck();
  startNavFeedSync();
  // The sources the AI summaries cite, read again 45 days after their last reading: a dead or changed one marks the
  // employer's summaries for a rewrite (the owner's ask, 2026-10-04: link rot).
  startSummaryLinkCheck();
  if (serveFromIndex) {
    return runIndexStartup(options);
  }

  const startupData = await scrapeJobsMain({ onProgress: onScrapeProgress });
  const jobs = startupData.jobs;
  const scrapeLoadDebugStats = startupData.scrapeLoadDebugStats;
  const debugCoverageStats = searchDebugEnabled && scrapeLoadDebugStats
    ? computeServerDebugCoverageStats(jobs, scrapeLoadDebugStats)
    : null;
  console.log(`Loaded ${jobs.length} jobs at startup.`);

  searchMain.clearCache();
  top100Search.clearCache();
  console.log('[Startup] Cleared search caches after loading the complete job corpus.');

  const doneSortQuality = startTimer(`sortJobsByCompanyQuality (${jobs.length} jobs)`);
  sortJobsByCompanyQuality(jobs);
  doneSortQuality();
  console.log('[Startup] Jobs sorted by quality score.');
  logQualityExtremes(jobs, 10);

  const doneSearchSuggestions = startTimer(`rebuildSearchSuggestions (${jobs.length} jobs)`);
  rebuildSearchSuggestions(jobs);
  doneSearchSuggestions();
  console.log(`Built search suggestion index with ${getSearchSuggestionCount()} unique terms.`);

  if (haystackWarmupEnabled) {
    warmHaystackAsync(jobs);
  } else {
    console.log('[Haystack] Warmup skipped (HAYSTACK_WARMUP_ENABLED not set) — cache will build lazily on first search.');
  }

  let cachedTagCloud: TagCloudEntry[] = [];
  if (process.env.TAG_CLOUD_WARMUP_ENABLED === 'true') {
    const doneTagCloud = startTimer(`buildTagCloud (${jobs.length} jobs, top 500)`);
    cachedTagCloud = buildTagCloud(jobs, 500);
    doneTagCloud();
    console.log(`Built tag cloud with ${cachedTagCloud.length} entries.`);
  } else {
    console.log('[TagCloud] Warmup skipped (TAG_CLOUD_WARMUP_ENABLED not set) — cache will build lazily.');
  }

  const doneTop100 = startTimer('top100Search.refresh');
  const cached = await top100Search.refresh(jobs);
  doneTop100();
  console.log(`Built default cached search results: ${cached.results.length}/${cached.total}`);

  // 9.14.0 (the owner, 2026-10-09: "combine that with the main call so there's no second pass & every employer gets
  // categorized"): the main call answers the organisation type, and the categories come from it (EmployerImpactCategoryStore.ts);
  // the separate classification pass no longer starts.

  return {
    jobs,
    scrapeLoadDebugStats,
    debugCoverageStats,
    cachedTagCloud,
  };
}

/**
 * SEARCH_BACKEND=index: nothing is loaded into memory. Search works right away off the index; a
 * maintenance pass refreshes derived data and starts background work, the scrapers refresh stale
 * sources into the jobs DB (and index), and a second pass picks up what they added.
 */
async function runIndexStartup(options: RunStartupLogicOptions): Promise<StartupLogicResult> {
  const { top100Search, onScrapeProgress } = options;
  console.log('[Startup] SEARCH_BACKEND=index: serving from the search index; no job pool is loaded.');
  void runIndexMaintenance('startup');

  const doneTop100 = startTimer('top100Search.refresh (index)');
  const cached = await top100Search.refresh([]);
  doneTop100();
  console.log(`Built default cached search results: ${cached.results.length}/${cached.total}`);

  // At most one scrape pass every 24 hours, across restarts (repeatScrapePasses.ts; the owner, 2026-10-17).
  const scraping = shouldScrapeInCurrentEnv();
  const waitMs = scraping ? msUntilNextScrapePass(scrapePassIntervalMs()) : 0;
  let scrapeLoadDebugStats = buildScrapeLoadDebugStats([]);
  if (waitMs === 0) {
    if (scraping) recordScrapePassStart();
    const startupData = await scrapeJobsMain({ onProgress: onScrapeProgress, retainJobs: false });
    scrapeLoadDebugStats = startupData.scrapeLoadDebugStats;
    await runIndexMaintenance('scrape run finished');
  } else {
    console.log(`[Scraper] Last scrape pass started under ${Math.round(scrapePassIntervalMs() / 3_600_000)} hours ago: the next in ${Math.round(waitMs / 60_000)} minutes.`);
  }
  if (scraping) {
    const runPass = async () => {
      recordScrapePassStart();
      console.log('[Scraper] Scrape pass starting: sources due a refresh, and runs that stopped part way.');
      await scrapeJobsMain({ onProgress: onScrapeProgress, retainJobs: false });
      await runIndexMaintenance('scrape run finished');
    };
    void (async () => {
      if (waitMs > 0) {
        await new Promise((resolve) => setTimeout(resolve, waitMs));
        await runPass().catch((error) => console.error('[Scraper] A scrape pass failed:', error));
      }
      await repeatScrapePasses(runPass, scrapePassPauseMs());
    })();
  }

  return {
    jobs: [],
    scrapeLoadDebugStats,
    debugCoverageStats: getIndexCoverageStats(),
    cachedTagCloud: getIndexTagCloud(),
  };
}
