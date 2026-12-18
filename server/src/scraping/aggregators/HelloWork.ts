// DISABLED (HelloWork): do not scrape this source. Why: Hello Work allows reposting only if the site
// shows its operator's business name, address and phone number and names the operator on the pages
// that list its jobs; the site owner chose not to publish those
// (https://www.hellowork.mhlw.go.jp/info/sitepolicy.html). Only re-enable once those conditions are
// met (see SourceTerms.ts for all of them). It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllHelloWorkJobs } from './HelloWorkAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HelloWorkScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHelloWorkJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Hello Work jobs:', error);
      return [];
    }
  }
}
