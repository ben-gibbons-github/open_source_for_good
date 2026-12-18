// DISABLED (WorkingNomads): do not scrape this source. Why: workingnomads.com (its JSON feed is
// undocumented) is a job board that doesn't offer its listings for reuse; needs its written permission
// (https://www.workingnomads.com/terms-and-conditions). Only re-enable with the board's written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import { fetchAllWorkingNomadsJobs } from './WorkingNomadsAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class WorkingNomadsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllWorkingNomadsJobs();
    } catch (error) {
      console.error('Error scraping Working Nomads jobs:', error);
      return [];
    }
  }
}