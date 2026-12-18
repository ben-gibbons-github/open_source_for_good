// DISABLED (K12JobSpot): do not scrape this source. Why: k12jobspot.com terms forbid data mining,
// robots and similar data gathering tools (https://www.k12jobspot.com/TermsOfUse). Only re-enable with
// the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllK12JobSpotJobs } from './K12JobSpotAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class K12JobSpotScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllK12JobSpotJobs();
    } catch (error) {
      scrapeLog.error('Error scraping K12JobSpot jobs:', error);
      return [];
    }
  }
}
