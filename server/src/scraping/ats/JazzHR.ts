import { fetchAllJazzHRJobs } from './JazzHRAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JazzHRScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJazzHRJobs();
    } catch (error) {
      scrapeLog.error('Error scraping JazzHR jobs:', error);
      return [];
    }
  }
}
