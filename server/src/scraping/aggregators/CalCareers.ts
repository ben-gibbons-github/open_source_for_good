import { fetchAllCalCareersJobs } from './CalCareersAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class CalCareersScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllCalCareersJobs();
    } catch (error) {
      scrapeLog.error('Error scraping CalCareers jobs:', error);
      return [];
    }
  }
}
