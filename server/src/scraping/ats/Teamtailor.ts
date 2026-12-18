import { fetchAllTeamtailorJobs } from './TeamtailorAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TeamtailorScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTeamtailorJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Teamtailor jobs:', error);
      return [];
    }
  }
}
