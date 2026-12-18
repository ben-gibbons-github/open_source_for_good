// DISABLED (APEC): do not scrape this source. Why: apec.fr terms forbid extracting a substantial part
// of its job offers (EU database right)
// (https://corporate.apec.fr/home/informations-legales-et-conditio.html). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllApecJobs } from './ApecAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class APECScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllApecJobs();
    } catch (error) {
      scrapeLog.error('Error scraping APEC jobs:', error);
      return [];
    }
  }
}
