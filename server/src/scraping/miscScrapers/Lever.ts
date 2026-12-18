import { fetchAllLeverJobs } from './LeverAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class LeverScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllLeverJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Lever jobs:', error);
      return [];
    }
  }
}
