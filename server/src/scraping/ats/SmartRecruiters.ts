// DISABLED (SmartRecruiters): do not scrape this source. Why: SmartRecruiters' Candidate Terms of Use
// forbid using "automatic means to access content or data from other users", and its postings API
// admits only LinkedIn's bot (robots.txt), so it controls who takes job postings by machine; reading
// the same postings from career pages would sidestep that
// (https://www.smartrecruiters.com/legal/terms-of-use/). Only re-enable with SmartRecruiters' written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

// The public career pages; the JSON API (SmartRecruitersAPI.ts) is closed to crawlers by robots.txt.
import { fetchAllSmartRecruitersSiteJobs } from './SmartRecruitersSiteAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class SmartRecruitersScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSmartRecruitersSiteJobs();
    } catch (error) {
      scrapeLog.error('Error scraping SmartRecruiters jobs:', error);
      return [];
    }
  }
}
