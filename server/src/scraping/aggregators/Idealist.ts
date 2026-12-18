// DISABLED (Idealist): do not scrape this source. Why: idealist.org terms forbid bots and scraping or
// republishing its listings (https://www.idealist.org/en/terms-of-service). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllIdealistJobs } from './IdealistAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class IdealistScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllIdealistJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Idealist jobs:', error);
      return [];
    }
  }
}
