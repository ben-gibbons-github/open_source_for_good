import { fetchAllChileBneJobs } from './ChileBneAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ChileBneScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllChileBneJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Chile BNE jobs:', error);
      return [];
    }
  }
}
