// DISABLED (Bamboo): do not scrape this source. Why: BambooHR marks every careers page, the job list
// and each job alike, <meta name="robots" content="noindex">, asking search engines to keep its
// customers' job pages out of search, and we are a job search engine. Only re-enable if BambooHR
// drops the tag or gives written permission. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.
import type { ScrapedJob } from './ScrapedJob.js';
import { fetchPortalJobsFromEndpointList } from './GenericEndpointPortalAPI.js';
import { fetchPortalFallbackJobs } from './TerraBoardFallback.js';

export async function fetchAllBambooJobs(): Promise<ScrapedJob[]> {
  const direct = await fetchPortalJobsFromEndpointList({
    source: 'Bamboo',
    envVar: 'BAMBOO_FEED_ENDPOINTS',
  });

  if (direct.length > 0) {
    return direct;
  }

  return fetchPortalFallbackJobs('Bamboo', (url) => /bamboohr\.com/i.test(url));
}
