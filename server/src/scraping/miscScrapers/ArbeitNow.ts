import { fetchAllArbeitNowJobs } from './ArbeitNowAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ArbeitNowScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllArbeitNowJobs();
    } catch (error) {
      scrapeLog.error('Error scraping ArbeitNow jobs:', error);
      return [];
    }
  }
}
