// DISABLED (UKG): do not scrape this source. Why: robots.txt disallows */JobBoardView, the only way
// UKG boards list their jobs. Only re-enable if its robots.txt comes to allow the pages it needs. It
// is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllUkgJobs } from './UkgAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class UkgScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllUkgJobs();
    } catch (error) {
      scrapeLog.error('Error scraping UKG jobs:', error);
      return [];
    }
  }
}
