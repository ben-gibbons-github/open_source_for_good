import { fetchAllAdpMyJobsJobs } from './AdpMyJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class AdpMyJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllAdpMyJobsJobs();
    } catch (error) {
      scrapeLog.error('Error scraping ADP MyJobs jobs:', error);
      return [];
    }
  }
}
