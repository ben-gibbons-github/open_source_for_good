// DISABLED (Rippling): do not scrape this source. Why: Rippling's job boards link its User Terms,
// which bind site visitors and forbid extracting data from Rippling "for use outside of the Rippling
// Services, including through automated tools... or as part of any data aggregation service"
// (https://static-assets.ripplingcdn.com/legal/en-US/user_terms_of_service.html). Only re-enable with
// the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchAllRipplingJobs } from './RipplingAPI.js';

export default class RipplingScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    return fetchAllRipplingJobs();
  }
}