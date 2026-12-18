import { fetchAllFreshteamJobs } from './FreshteamAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class FreshteamScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllFreshteamJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Freshteam jobs:', error);
      return [];
    }
  }
}
