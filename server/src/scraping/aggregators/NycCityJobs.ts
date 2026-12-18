import { fetchAllNycCityJobs } from './NycCityJobsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class NycCityJobsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllNycCityJobs();
    } catch (error) {
      scrapeLog.error('Error scraping NYC city jobs:', error);
      return [];
    }
  }
}
