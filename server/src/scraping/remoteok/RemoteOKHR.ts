import { fetchAllRemoteOkHrJobs } from './RemoteOKHRAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKHRScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkHrJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKHR jobs:', error);
      return [];
    }
  }
}
