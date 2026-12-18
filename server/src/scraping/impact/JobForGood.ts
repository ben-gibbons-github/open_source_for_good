// DISABLED (JobForGood): do not scrape this source. Why: reads idealist.org, whose terms forbid bots
// and scraping or republishing its listings (https://www.idealist.org/en/terms-of-service). Only
// re-enable with the source's written permission, or if its terms change. It is blocked in
// BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllJobForGoodJobs } from './JobForGoodAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JobForGoodScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJobForGoodJobs();
    } catch (error) {
      scrapeLog.error('Error scraping JobForGood jobs:', error);
      return [];
    }
  }
}
