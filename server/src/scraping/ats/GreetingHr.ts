import { fetchAllGreetingHrJobs } from './GreetingHrAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class GreetingHrScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllGreetingHrJobs();
    } catch (error) {
      scrapeLog.error('Error scraping GreetingHR jobs:', error);
      return [];
    }
  }
}
