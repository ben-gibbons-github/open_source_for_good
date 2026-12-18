import { fetchAllWorkdayJobs } from './WorkdayAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class WorkdayScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllWorkdayJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Workday jobs:', error);
      return [];
    }
  }
}
