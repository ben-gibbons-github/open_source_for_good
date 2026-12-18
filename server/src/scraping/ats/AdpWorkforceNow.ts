import { fetchAllAdpWorkforceNowJobs } from './AdpWorkforceNowAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class AdpWorkforceNowScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllAdpWorkforceNowJobs();
    } catch (error) {
      scrapeLog.error('Error scraping ADP Workforce Now jobs:', error);
      return [];
    }
  }
}
