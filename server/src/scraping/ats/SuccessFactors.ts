import { fetchAllSuccessFactorsJobs } from './SuccessFactorsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class SuccessFactorsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSuccessFactorsJobs();
    } catch (error) {
      scrapeLog.error('Error scraping SuccessFactors jobs:', error);
      return [];
    }
  }
}
