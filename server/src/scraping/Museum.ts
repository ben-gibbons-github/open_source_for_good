// DISABLED (Museum): do not scrape this source. Why: the AAM job board is a job board that doesn't
// offer its listings for reuse; needs its written permission. Only re-enable with the board's written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import { fetchAllMuseumJobs } from './MuseumAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class MuseumScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllMuseumJobs();
    } catch (error) {
      console.error('Error scraping Museum jobs:', error);
      return [];
    }
  }
}
