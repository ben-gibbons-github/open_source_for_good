// DISABLED (TheMuse): do not scrape this source. Why: The Muse's API terms require a registered app
// and forbid cloning its content; we'd been calling it unregistered
// (https://www.themuse.com/developers/api/v2/terms). Only re-enable once our use meets the API's
// terms, or with the provider's written permission. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllTheMuseJobs } from './TheMuseAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TheMuseScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTheMuseJobs();
    } catch (error) {
      scrapeLog.error('Error scraping The Muse jobs:', error);
      return [];
    }
  }
}
