import { fetchAllFranceTravailJobs } from './FranceTravailAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class FranceTravailScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllFranceTravailJobs();
    } catch (error) {
      scrapeLog.error('Error scraping France Travail jobs:', error);
      return [];
    }
  }
}
