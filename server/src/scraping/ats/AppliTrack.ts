import { fetchAllAppliTrackJobs } from './AppliTrackAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class AppliTrackScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllAppliTrackJobs();
    } catch (error) {
      scrapeLog.error('Error scraping AppliTrack jobs:', error);
      return [];
    }
  }
}
