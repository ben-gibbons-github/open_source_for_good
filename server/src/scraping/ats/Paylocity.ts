import { fetchAllPaylocityJobs } from './PaylocityAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PaylocityScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPaylocityJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Paylocity jobs:', error);
      return [];
    }
  }
}
