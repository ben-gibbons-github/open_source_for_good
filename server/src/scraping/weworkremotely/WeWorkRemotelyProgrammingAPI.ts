// DISABLED (WeWorkRemotelyProgramming): do not scrape this source. Why: We Work Remotely is a job
// board that doesn't offer its listings for reuse; needs its written permission. Only re-enable with
// the board's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchWeWorkRemotelyCategories } from './WeWorkRemotelyRss.js';

export async function fetchAllWeWorkRemotelyProgrammingJobs(): Promise<ScrapedJob[]> {
  return fetchWeWorkRemotelyCategories('WeWorkRemotelyProgramming', 'Programming', ['remote-programming-jobs', 'remote-full-stack-programming-jobs', 'remote-back-end-programming-jobs', 'remote-front-end-programming-jobs', 'remote-devops-sysadmin-jobs']);
}
