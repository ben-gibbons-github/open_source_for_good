import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllJoobleV2Jobs } from './JoobleV2API.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JoobleV2Scraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJoobleV2Jobs();
    } catch (error) {
      scrapeLog.error('Error scraping Jooble V2 jobs:', error);
      return [];
    }
  }
}