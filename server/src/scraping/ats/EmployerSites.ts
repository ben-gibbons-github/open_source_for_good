import { fetchAllEmployerSitesJobs } from './EmployerSitesAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class EmployerSitesScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllEmployerSitesJobs();
    } catch (error) {
      scrapeLog.error('Error scraping employer career sites:', error);
      return [];
    }
  }
}
