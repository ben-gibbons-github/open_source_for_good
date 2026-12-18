import { fetchAllSoftgardenJobs } from './SoftgardenAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class SoftgardenScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSoftgardenJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Softgarden career sites:', error);
      return [];
    }
  }
}
