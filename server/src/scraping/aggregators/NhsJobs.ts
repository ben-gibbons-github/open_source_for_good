// DISABLED (NHSJobs): do not scrape this source. Why: jobs.nhs.uk allows extracts for personal
// non-commercial use only; copying, republishing or displaying its content needs its prior written
// agreement (https://www.jobs.nhs.uk/candidate/acceptable-use). Only re-enable with the source's
// written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllNhsJobs } from './UkPublicSectorAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class NhsJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllNhsJobs();
    } catch (error) {
      scrapeLog.error('Error scraping NHS Jobs:', error);
      return [];
    }
  }
}
