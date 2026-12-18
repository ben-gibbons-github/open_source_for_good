// DISABLED (Bamboo): do not scrape this source. Why: BambooHR marks every careers page, the job list
// and each job alike, <meta name="robots" content="noindex">, asking search engines to keep its
// customers' job pages out of search, and we are a job search engine. Only re-enable if BambooHR
// drops the tag or gives written permission. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.
import { fetchAllBambooJobs } from './BambooAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class BambooScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllBambooJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Bamboo jobs:', error);
      return [];
    }
  }
}
