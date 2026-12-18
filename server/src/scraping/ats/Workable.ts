import { fetchAllWorkableJobs } from './WorkableAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class WorkableScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllWorkableJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Workable jobs:', error);
      return [];
    }
  }
}
