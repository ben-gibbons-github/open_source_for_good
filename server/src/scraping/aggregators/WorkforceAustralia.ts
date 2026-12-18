// DISABLED (WorkforceAustralia): do not scrape this source. Why: robots.txt disallows the whole site
// for crawlers other than named search engines. Only re-enable if its robots.txt comes to allow the
// pages it needs. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import { fetchAllWorkforceAustraliaJobs } from './WorkforceAustraliaAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class WorkforceAustraliaScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllWorkforceAustraliaJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Workforce Australia jobs:', error);
      return [];
    }
  }
}
