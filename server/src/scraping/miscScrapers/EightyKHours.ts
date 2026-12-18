// DISABLED (80kHours): do not scrape this source. Why: the 80,000 Hours job board is a job board that
// doesn't offer its listings for reuse; needs its written permission. Only re-enable with the board's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import { fetchAll80KHoursJobs } from './EightyKHoursAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EightyKHoursScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAll80KHoursJobs();
    } catch (error) {
      scrapeLog.error('Error scraping 80kHours jobs:', error);
      return [];
    }
  }
}
