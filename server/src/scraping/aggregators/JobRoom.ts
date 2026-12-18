// DISABLED (JobRoom): do not scrape this source. Why: SECO holds the copyright in Job-Room/work.swiss
// job ads; reproducing them needs its prior written consent
// (https://www.arbeit.swiss/en/legal-information). Only re-enable with the source's written
// permission, or if its terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts)
// since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllJobRoomJobs } from './JobRoomAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JobRoomScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJobRoomJobs();
    } catch (error) {
      scrapeLog.error('Error scraping job-room.ch jobs:', error);
      return [];
    }
  }
}
