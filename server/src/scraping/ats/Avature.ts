import { fetchAllAvatureJobs } from './AvatureAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class AvatureScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllAvatureJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Avature jobs:', error);
      return [];
    }
  }
}
