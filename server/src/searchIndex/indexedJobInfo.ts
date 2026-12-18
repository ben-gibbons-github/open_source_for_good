import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';

// Search with SEARCH_BACKEND=index ranks "light" jobs built from the search index: every field
// ranking reads, but no description (a search loads full postings only for the page it returns).
// What ranking would otherwise read from the description comes from here instead. Kept in a
// WeakMap, not on the job, so it never reaches clients.

// Bits 1, 2, 4, 8 and 256 were the remote, hybrid and below-minimum-pay marks: gone with the location systems (software has no location).
/** The posting has no description. */
export const FLAG_NO_DESCRIPTION = 16;
/** The job carries its own audit / impact numbers (legacy per-job AI fields). */
export const FLAG_JOB_AUDIT = 32;
export const FLAG_JOB_IMPACT = 64;
/** The posting has closed: its page answered 404 or 410 at the last page check (PageSignalsStore.isClosedJobPage). */
export const FLAG_CLOSED = 128;

export interface IndexedJobInfo {
  componentName: string;
  jobKey: string;
  rid: number;
  flags: number;
  /** Decoded haystack: JobTokenRecord layout over the search index's vocabulary ids. */
  record: Uint32Array;
}

const infoByJob = new WeakMap<ScrapedJob, IndexedJobInfo>();

export function setIndexedJobInfo(job: ScrapedJob, info: IndexedJobInfo): void {
  infoByJob.set(job, info);
}

/** Set only on light jobs (no description loaded). */
export function getIndexedJobInfo(job: ScrapedJob): IndexedJobInfo | undefined {
  return infoByJob.get(job);
}
