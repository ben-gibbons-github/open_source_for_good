import { fetchAllRemoteOkSalesJobs } from './RemoteOKSalesAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKSalesScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkSalesJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKSales jobs:', error);
      return [];
    }
  }
}
