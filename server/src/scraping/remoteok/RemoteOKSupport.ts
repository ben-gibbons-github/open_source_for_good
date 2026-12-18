import { fetchAllRemoteOkSupportJobs } from './RemoteOKSupportAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKSupportScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkSupportJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKSupport jobs:', error);
      return [];
    }
  }
}
