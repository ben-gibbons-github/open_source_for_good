// DISABLED (HackerNewsWhoIsHiring): do not scrape this source. Why: Y Combinator's terms cover Hacker
// News (all ycombinator.com subdomains) and forbid scraping, copying or distributing its content
// except as expressly authorized; its API gives access, not a licence to republish
// (https://www.ycombinator.com/legal). Only re-enable with the source's written permission, or if its
// terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import { fetchAllHackerNewsWhoIsHiringJobs } from './HackerNewsWhoIsHiringAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HackerNewsWhoIsHiringScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHackerNewsWhoIsHiringJobs();
    } catch (error) {
      scrapeLog.error('Error scraping HackerNewsWhoIsHiring jobs:', error);
      return [];
    }
  }
}
