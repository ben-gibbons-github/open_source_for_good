// DISABLED (JSearch): do not scrape this source. Why: resells listings gathered from Google for Jobs
// and job boards without their permission. Only re-enable once our use meets the API's terms, or with
// the provider's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import { fetchAllJSearchJobs } from './JSearchAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JSearchScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJSearchJobs();
    } catch (error) {
      scrapeLog.error('Error scraping JSearch jobs:', error);
      return [];
    }
  }
}
