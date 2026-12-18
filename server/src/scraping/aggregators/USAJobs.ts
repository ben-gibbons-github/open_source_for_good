import { fetchAllUsaJobs } from './USAJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class UsaJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllUsaJobs();
    } catch (error) {
      scrapeLog.error('Error scraping USAJobs:', error);
      return [];
    }
  }
}
