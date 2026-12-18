import { fetchAllJobviteJobs } from './JobviteAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class JobviteScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllJobviteJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Jobvite jobs:', error);
      return [];
    }
  }
}
