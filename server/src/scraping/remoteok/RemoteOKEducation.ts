import { fetchAllRemoteOkEducationJobs } from './RemoteOKEducationAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class RemoteOKEducationScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllRemoteOkEducationJobs();
    } catch (error) {
      scrapeLog.error('Error scraping RemoteOKEducation jobs:', error);
      return [];
    }
  }
}
