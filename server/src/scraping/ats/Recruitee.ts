import { fetchAllRecruiteeJobs } from './RecruiteeAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RecruiteeScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRecruiteeJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Recruitee jobs:', error);
      return [];
    }
  }
}