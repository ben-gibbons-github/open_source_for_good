import { fetchAllAshbyJobs } from './AshbyAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class AshbyScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllAshbyJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Ashby jobs:', error);
      return [];
    }
  }
}
