// DISABLED (SmartRecruiters): do not scrape this source. Why: SmartRecruiters' Candidate Terms of Use
// forbid using "automatic means to access content or data from other users", and its postings API
// admits only LinkedIn's bot (robots.txt), so it controls who takes job postings by machine; reading
// the same postings from career pages would sidestep that
// (https://www.smartrecruiters.com/legal/terms-of-use/). Only re-enable with SmartRecruiters' written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import { fetchAllSmartRecruitersJobs } from './SmartRecruitersAPI.js';
import type { ScrapedJob } from './ScrapedJob.js';

export default class SmartRecruitersScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSmartRecruitersJobs();
    } catch (error) {
      console.error('Error scraping SmartRecruiters jobs:', error);
      return [];
    }
  }
}
