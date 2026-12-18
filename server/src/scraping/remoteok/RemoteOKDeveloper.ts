import { fetchAllRemoteOkDeveloperJobs } from './RemoteOKDeveloperAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKDeveloperScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkDeveloperJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKDeveloper jobs:', error);
      return [];
    }
  }
}
