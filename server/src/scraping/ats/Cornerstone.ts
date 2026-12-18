import { fetchAllCornerstoneJobs } from './CornerstoneAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class CornerstoneScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllCornerstoneJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Cornerstone jobs:', error);
      return [];
    }
  }
}
