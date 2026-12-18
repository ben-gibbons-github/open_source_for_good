// DISABLED (DynamiteJobsRSS): do not scrape this source. Why: dynamitejobs.com is a job board that
// doesn't offer its listings for reuse; needs its written permission. Only re-enable with the board's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import { fetchAllDynamiteJobsRssJobs } from './DynamiteJobsRSSAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class DynamiteJobsRssScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllDynamiteJobsRssJobs();
    } catch (error) {
      scrapeLog.error('Error scraping DynamiteJobsRSS jobs:', error);
      return [];
    }
  }
}
