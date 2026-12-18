import { fetchAllSymplrJobs } from './SymplrAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class SymplrScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllSymplrJobs();
    } catch (error) {
      scrapeLog.error('Error scraping symplr jobs:', error);
      return [];
    }
  }
}
