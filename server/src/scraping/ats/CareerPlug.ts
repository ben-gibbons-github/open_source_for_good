import { fetchAllCareerPlugJobs } from './CareerPlugAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class CareerPlugScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllCareerPlugJobs();
    } catch (error) {
      scrapeLog.error('Error scraping CareerPlug jobs:', error);
      return [];
    }
  }
}
