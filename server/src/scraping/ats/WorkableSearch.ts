import { fetchAllWorkableSearchJobs } from './WorkableSearchAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class WorkableSearchScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllWorkableSearchJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Workable search jobs:', error);
      return [];
    }
  }
}
