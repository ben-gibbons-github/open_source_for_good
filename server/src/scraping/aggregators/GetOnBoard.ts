import { fetchAllGetOnBoardJobs } from './GetOnBoardAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class GetOnBoardScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllGetOnBoardJobs();
    } catch (error) {
      scrapeLog.error('Error scraping GetOnBoard jobs:', error);
      return [];
    }
  }
}
