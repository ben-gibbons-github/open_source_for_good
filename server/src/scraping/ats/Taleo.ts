import { fetchAllTaleoJobs } from './TaleoAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TaleoScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTaleoJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Taleo jobs:', error);
      return [];
    }
  }
}
