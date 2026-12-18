import { fetchAllRemoteOkDataJobs } from './RemoteOKDataAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKDataScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkDataJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKData jobs:', error);
      return [];
    }
  }
}
