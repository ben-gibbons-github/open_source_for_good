// DISABLED (Careerjet): do not scrape this source. Why: Careerjet's API serves live searches: each
// call must carry the IP address and browser of the visitor who searched. Storing results in advance
// needs Careerjet's written permission (https://www.careerjet.com/partners/api/). Only re-enable once
// our use meets the API's terms, or with the provider's written permission. It is blocked in
// BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllCareerjetJobs } from './CareerjetAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class CareerjetScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllCareerjetJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Careerjet jobs:', error);
      return [];
    }
  }
}
