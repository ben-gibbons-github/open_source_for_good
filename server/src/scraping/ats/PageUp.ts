import { fetchAllPageUpJobs } from './PageUpAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PageUpScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPageUpJobs();
    } catch (error) {
      scrapeLog.error('Error scraping PageUp jobs:', error);
      return [];
    }
  }
}
