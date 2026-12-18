import { fetchAllHimalayasJobs } from '../miscScrapers/HimalayasAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HimalayasScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHimalayasJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Himalayas jobs:', error);
      return [];
    }
  }
}