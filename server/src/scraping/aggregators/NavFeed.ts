import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { navFeedToken } from './NavFeedAPI.js';
import { currentNavJobs, syncNavFeedOnce } from './NavFeedSync.js';

// NAV's ads are kept current by the background sync (NavFeedSync.ts). A scheduled run catches up for a
// few minutes, then hands back the ads we hold so they count as seen and don't turn stale.
export default class NavFeedScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    if (!navFeedToken()) {
      scrapeLog.info('[NAV] NAV_FEED_TOKEN is not set: not reading NAV\'s feed.');
      return [];
    }
    try {
      await syncNavFeedOnce(4 * 60 * 1000);
      return await currentNavJobs();
    } catch (error) {
      scrapeLog.error('Error syncing NAV jobs:', error);
      return [];
    }
  }
}
