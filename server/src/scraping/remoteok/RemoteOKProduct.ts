import { fetchAllRemoteOkProductJobs } from './RemoteOKProductAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKProductScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkProductJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKProduct jobs:', error);
      return [];
    }
  }
}
