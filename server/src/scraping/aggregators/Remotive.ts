import { fetchAllRemotiveJobs } from './RemotiveAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemotiveScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemotiveJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Remotive jobs:', error);
      return [];
    }
  }
}
