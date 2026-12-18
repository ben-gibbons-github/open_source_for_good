import { fetchAllRadancyJobs } from './RadancyAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RadancyScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRadancyJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Radancy career sites:', error);
      return [];
    }
  }
}
