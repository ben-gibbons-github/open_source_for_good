import { fetchAllBrassRingJobs } from './BrassRingAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class BrassRingScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllBrassRingJobs();
    } catch (error) {
      scrapeLog.error('Error scraping BrassRing jobs:', error);
      return [];
    }
  }
}
