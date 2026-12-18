// DISABLED (IdealistNonprofitJobs): do not scrape this source. Why: idealist.org terms forbid bots and
// scraping or republishing its listings (https://www.idealist.org/en/terms-of-service). Only re-enable
// with the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllIdealistNonprofitJobs } from './IdealistNonprofitJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class IdealistNonprofitJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllIdealistNonprofitJobs();
    } catch (error) {
      scrapeLog.error('Error scraping IdealistNonprofitJobs:', error);
      return [];
    }
  }
}
