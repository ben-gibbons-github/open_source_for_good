import { fetchAllEdJoinJobs } from './EdJoinAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EdJoinScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllEdJoinJobs();
    } catch (error) {
      scrapeLog.error('Error scraping EdJoin jobs:', error);
      return [];
    }
  }
}
