import { fetchAllJoobleJobs } from './JoobleAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JoobleScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJoobleJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Jooble jobs:', error);
      return [];
    }
  }
}
