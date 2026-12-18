// DISABLED (JobBank): do not scrape this source. Why: jobbank.gc.ca terms forbid any script, robot,
// spider, web crawler or screen scraper (its monthly open-data files are the licensed route)
// (https://www.jobbank.gc.ca/termsofuseemployer). Only re-enable with the source's written permission,
// or if its terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import { fetchAllJobBankJobs } from './JobBankAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JobBankScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJobBankJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Job Bank jobs:', error);
      return [];
    }
  }
}
