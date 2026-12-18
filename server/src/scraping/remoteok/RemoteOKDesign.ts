import { fetchAllRemoteOkDesignJobs } from './RemoteOKDesignAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKDesignScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkDesignJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKDesign jobs:', error);
      return [];
    }
  }
}
