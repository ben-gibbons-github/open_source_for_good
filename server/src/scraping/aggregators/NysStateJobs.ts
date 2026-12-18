import { fetchAllNysStateJobs } from './NysStateJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class NysStateJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllNysStateJobs();
    } catch (error) {
      scrapeLog.error('Error scraping StateJobsNY:', error);
      return [];
    }
  }
}
