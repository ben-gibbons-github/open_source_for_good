import { fetchAllIcimsJobs } from './ICimsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ICimsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllIcimsJobs();
    } catch (error) {
      scrapeLog.error('Error scraping iCIMS jobs:', error);
      return [];
    }
  }
}
