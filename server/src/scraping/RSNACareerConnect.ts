// DISABLED (RSNACareerConnect): do not scrape this source. Why: RSNA Career Connect is a job board
// that doesn't offer its listings for reuse; needs its written permission. Only re-enable with the
// board's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import { fetchAllRsnaCareerConnectJobs } from './RSNACareerConnectAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class RSNACareerConnectScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRsnaCareerConnectJobs();
    } catch (error) {
      console.error('Error scraping RSNACareerConnect:', error);
      return [];
    }
  }
}
