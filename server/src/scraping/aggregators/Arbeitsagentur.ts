// DISABLED (Arbeitsagentur): do not scrape this source. Why: arbeitsagentur.de terms forbid robots,
// web spiders and similar tools, and using its interfaces other than as the BA intends; there is no
// official API (https://www.arbeitsagentur.de/nutzungsbedingungen). Only re-enable with the source's
// written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { fetchAllArbeitsagenturJobs } from './ArbeitsagenturAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class ArbeitsagenturScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllArbeitsagenturJobs();
    } catch (error) {
      scrapeLog.error('Error scraping Arbeitsagentur jobs:', error);
      return [];
    }
  }
}
