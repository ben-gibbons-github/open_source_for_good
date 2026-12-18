

import { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllClimatebaseJobs } from './ClimateBaseAPI.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ClimateBaseScraper {
    async scrapeJobs(): Promise<ScrapedJob[]> {
        try {
            return await fetchAllClimatebaseJobs();
        } catch (error) {
            scrapeLog.error('Error scraping ClimateBase jobs:', error);
            return [];
        }
    }
}
