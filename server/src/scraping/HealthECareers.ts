// DISABLED (HealthECareers): do not scrape this source. Why: healthecareers.com is a job board that
// doesn't offer its listings for reuse; needs its written permission. Only re-enable with the board's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import { fetchAllHealthECareersJobs } from './HealthECareersAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class HealthECareersScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHealthECareersJobs();
    } catch (error) {
      console.error('Error scraping HealthECareers:', error);
      return [];
    }
  }
}
