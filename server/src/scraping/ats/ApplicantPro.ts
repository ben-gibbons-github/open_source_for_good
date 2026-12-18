import { fetchAllApplicantProJobs } from './ApplicantProAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ApplicantProScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllApplicantProJobs();
    } catch (error) {
      scrapeLog.error('Error scraping ApplicantPro jobs:', error);
      return [];
    }
  }
}
