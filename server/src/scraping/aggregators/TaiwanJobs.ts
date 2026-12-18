import { fetchAllTaiwanJobs } from './TaiwanJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TaiwanJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTaiwanJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Taiwan Jobs:', error);
      return [];
    }
  }
}
