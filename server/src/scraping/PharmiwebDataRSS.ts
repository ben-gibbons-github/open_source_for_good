// DISABLED (PharmiwebDataRSS): do not scrape this source. Why: PharmiWeb.jobs is a job board that
// doesn't offer its listings for reuse; needs its written permission. Only re-enable with the board's
// written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28;
// see ScrapingPolicy.md.

import { fetchAllPharmiwebDataRssJobs } from './PharmiwebDataRSSAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class PharmiwebDataRssScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPharmiwebDataRssJobs();
    } catch (error) {
      console.error('Error scraping PharmiwebDataRSS:', error);
      return [];
    }
  }
}
