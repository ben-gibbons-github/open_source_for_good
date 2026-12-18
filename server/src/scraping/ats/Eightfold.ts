import { fetchAllEightfoldJobs } from './EightfoldAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EightfoldScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllEightfoldJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Eightfold jobs:', error);
      return [];
    }
  }
}
