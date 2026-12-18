import { fetchAllRemoteOkLegalJobs } from './RemoteOKLegalAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKLegalScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkLegalJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKLegal jobs:', error);
      return [];
    }
  }
}
