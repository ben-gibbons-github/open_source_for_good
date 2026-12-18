import { fetchAllRemoteOkJobs } from './RemoteOKAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOK jobs:', error);
      return [];
    }
  }
}
