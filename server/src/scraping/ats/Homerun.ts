import { fetchAllHomerunJobs } from './HomerunAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HomerunScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHomerunJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Homerun jobs:', error);
      return [];
    }
  }
}
