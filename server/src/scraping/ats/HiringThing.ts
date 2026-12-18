import { fetchAllHiringThingJobs } from './HiringThingAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HiringThingScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHiringThingJobs();
    } catch (error) {
      scrapeLog.error('Error scraping HiringThing career sites:', error);
      return [];
    }
  }
}
