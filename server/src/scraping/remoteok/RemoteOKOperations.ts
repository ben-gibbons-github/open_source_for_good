import { fetchAllRemoteOkOperationsJobs } from './RemoteOKOperationsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKOperationsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkOperationsJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKOperations jobs:', error);
      return [];
    }
  }
}
