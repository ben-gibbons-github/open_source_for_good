// DISABLED (LinkedInJobs): do not scrape this source. Why: robots.txt disallows the guest jobs API.
// Only re-enable if its robots.txt comes to allow the pages it needs. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllLinkedInJobs } from './LinkedInJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class LinkedInJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllLinkedInJobs();
    } catch (error) {
      scrapeLog.error('Error scraping LinkedIn jobs:', error);
      return [];
    }
  }
}
