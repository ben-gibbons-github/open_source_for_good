import { fetchAllHrmDirectJobs } from './HrmDirectAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HrmDirectScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHrmDirectJobs();
    } catch (error) {
      scrapeLog.error('Error scraping HRMDirect jobs:', error);
      return [];
    }
  }
}
