// DISABLED (SchoolSpring): do not scrape this source. Why: PowerSchool's SchoolSpring terms forbid
// extracting data with bots and web crawlers (https://www.schoolspring.com/termsofuse). Only re-enable
// with the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllSchoolSpringJobs } from './SchoolSpringAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class SchoolSpringScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSchoolSpringJobs();
    } catch (error) {
      scrapeLog.error('Error scraping SchoolSpring jobs:', error);
      return [];
    }
  }
}
