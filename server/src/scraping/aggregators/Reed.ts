import { fetchAllReedJobs } from './ReedAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ReedScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllReedJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Reed jobs:', error);
      return [];
    }
  }
}
