// DISABLED (TheirStack): do not scrape this source. Why: resells listings gathered from job boards
// without their permission. Only re-enable once our use meets the API's terms, or with the provider's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllTheirStackJobs } from './TheirStackAPI.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TheirStackScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTheirStackJobs();
    } catch (error) {
      scrapeLog.error('Error scraping TheirStack jobs:', error);
      return [];
    }
  }
}