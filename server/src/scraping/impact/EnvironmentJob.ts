// DISABLED (EnvironmentJob): do not scrape this source. Why: environmentjob.co.uk is a job board that
// doesn't offer its listings for reuse; needs its written permission. Only re-enable with the board's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import { fetchAllEnvironmentJobs } from './EnvironmentJobAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EnvironmentJobScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllEnvironmentJobs();
    } catch (error) {
      scrapeLog.error('Error scraping EnvironmentJob jobs:', error);
      return [];
    }
  }
}
