import { contentSignalsFor } from '../httpCache/RobotsPolicy.js';
import type { ScrapedJob } from '../ScrapedJob.js';
import { isLicensedSource } from '../SourceCompliance.js';
import { getPageCheck } from './PageSignalsStore.js';

/**
 * Whether a job's description may go into an AI prompt: not when its page's site says
 * Content-Signal ai-input=no (as last read by the page checks, or in the robots.txt read this run).
 * Licensed sources' jobs come under their own terms.
 */
export function aiInputAllowed(job: ScrapedJob): boolean {
  const url = String(job.source_url ?? '').trim();
  if (!url || isLicensedSource(String(job.source ?? ''))) return true;
  if (getPageCheck(url)?.aiInputNo) return false;
  try {
    return contentSignalsFor(new URL(url))?.['ai-input'] !== false;
  } catch {
    return true;
  }
}
