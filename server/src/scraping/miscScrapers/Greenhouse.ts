import { fetchAllGreenhouseJobs } from './GreenhouseAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class GreenhouseScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllGreenhouseJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Greenhouse jobs:', error);
      return [];
    }
  }
}
