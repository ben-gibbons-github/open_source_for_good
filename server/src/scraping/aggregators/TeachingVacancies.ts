import { fetchAllTeachingVacancies } from './UkPublicSectorAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class TeachingVacanciesScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllTeachingVacancies();
    } catch (error) {
      scrapeLog.error('Error scraping Teaching Vacancies:', error);
      return [];
    }
  }
}
