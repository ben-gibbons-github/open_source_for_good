import { fetchAllHealthcareSourceJobs } from './HealthcareSourceAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class HealthcareSourceScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllHealthcareSourceJobs();
    } catch (error) {
      scrapeLog.error('Error scraping HealthcareSource jobs:', error);
      return [];
    }
  }
}
