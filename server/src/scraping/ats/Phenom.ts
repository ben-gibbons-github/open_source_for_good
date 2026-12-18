import { fetchAllPhenomJobs } from './PhenomAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class PhenomScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllPhenomJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Phenom jobs:', error);
      return [];
    }
  }
}
