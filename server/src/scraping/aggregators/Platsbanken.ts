import { fetchAllPlatsbankenJobs } from './PlatsbankenAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PlatsbankenScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPlatsbankenJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Platsbanken jobs:', error);
      return [];
    }
  }
}
