import { fetchAllPinpointJobs } from './PinpointAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PinpointScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPinpointJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Pinpoint jobs:', error);
      return [];
    }
  }
}
