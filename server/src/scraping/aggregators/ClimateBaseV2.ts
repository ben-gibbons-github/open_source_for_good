// DISABLED (ClimateBase): do not scrape this source. Why: climatebase.org is a job board that doesn't
// offer its listings for reuse; needs its written permission. Only re-enable with the board's written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllClimateBaseV2Jobs } from './ClimateBaseV2API.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ClimateBaseScraperV2 {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllClimateBaseV2Jobs();
    } catch (error) {
      scrapeLog.error('Error scraping ClimateBase V2 jobs:', error);
      return [];
    }
  }
}