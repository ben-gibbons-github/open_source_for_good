import { fetchAllRemoteOkWritingJobs } from './RemoteOKWritingAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKWritingScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkWritingJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKWriting jobs:', error);
      return [];
    }
  }
}
