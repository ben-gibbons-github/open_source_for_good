import type { ScrapeLoadDebugStats } from '../ScrapeDebugTelemetry.js'
import type { ScrapedJob } from '../ScrapedJob.js'

export interface ScrapeJobsProgress {
  jobs: ScrapedJob[]
  scrapeLoadDebugStats: ScrapeLoadDebugStats
}

export interface ScrapeJobsOptions {
  onProgress?: (progress: ScrapeJobsProgress) => void
  /**
   * false (SEARCH_BACKEND=index): scrape stale components into the jobs DB and search index only;
   * nothing is loaded into memory and the returned job list is empty.
   */
  retainJobs?: boolean
}
