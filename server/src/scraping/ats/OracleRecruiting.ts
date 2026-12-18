import { fetchAllOracleRecruitingJobs } from './OracleRecruitingAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class OracleRecruitingScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllOracleRecruitingJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Oracle Recruiting jobs:', error);
      return [];
    }
  }
}
