import { fetchAllJobicyRssJobs } from './JobicyRSSAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JobicyRssScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJobicyRssJobs();
    } catch (error) {
      scrapeLog.error('Error scraping JobicyRSS jobs:', error);
      return [];
    }
  }
}
