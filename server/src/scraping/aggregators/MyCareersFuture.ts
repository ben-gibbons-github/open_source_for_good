// DISABLED (MyCareersFuture): do not scrape this source. Why: Workforce Singapore's terms: site
// content may not be reproduced, republished or displayed without its prior written permission
// (https://employer.mycareersfuture.gov.sg/terms-of-use). Only re-enable with the source's written
// permission, or if its terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts)
// since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllMyCareersFutureJobs } from './MyCareersFutureAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class MyCareersFutureScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllMyCareersFutureJobs();
    } catch (error) {
      scrapeLog.error('Error scraping MyCareersFuture jobs:', error);
      return [];
    }
  }
}
