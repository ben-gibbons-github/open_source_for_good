import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllPersonioJobs } from './PersonioAPI.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PersonioScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPersonioJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Personio jobs:', error);
      return [];
    }
  }
}