// DISABLED (CharityVolunteerJobs): do not scrape this source. Why: charityjob.co.uk is a job board
// that doesn't offer its listings for reuse; needs its written permission. Only re-enable with the
// board's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import { fetchAllCharityVolunteerJobs } from './CharityVolunteerJobsAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class CharityVolunteerJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllCharityVolunteerJobs();
    } catch (error) {
      console.error('Error scraping CharityVolunteerJobs:', error);
      return [];
    }
  }
}
