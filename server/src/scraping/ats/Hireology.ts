// DISABLED (Hireology): do not scrape this source. Why: Hireology's job pages link its Terms of Use,
// which make them part of its Site and forbid copying, distributing or republishing the Site's content
// without Hireology's written consent (https://www.hireology.com/terms). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllHireologyJobs } from './HireologyAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HireologyScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHireologyJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Hireology jobs:', error);
      return [];
    }
  }
}
