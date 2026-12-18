import { fetchAllRemoteOkFinanceJobs } from './RemoteOKFinanceAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKFinanceScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkFinanceJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKFinance jobs:', error);
      return [];
    }
  }
}
