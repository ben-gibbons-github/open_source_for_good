import { fetchAllEuresJobs } from './EuresAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EuresScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllEuresJobs();
    } catch (error) {
      scrapeLog.error('Error scraping EURES jobs:', error);
      return [];
    }
  }
}
