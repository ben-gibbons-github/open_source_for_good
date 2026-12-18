import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';

// Search with SEARCH_BACKEND=index ranks "light" jobs built from the search index: every field
// ranking reads, but no description (a search loads full postings only for the page it returns).
// What ranking would otherwise read from the description comes from here instead. Kept in a
// WeakMap, not on the job, so it never reaches clients.

/** isRemoteJob() on the full posting (location, remote, type and description). */
export const FLAG_REMOTE = 1;
/** isHybridJob() on the full posting. */
export const FLAG_HYBRID = 2;
/** The description itself mentions remote work ("remote", "anywhere", ...). */
export const FLAG_DESCRIPTION_REMOTE = 4;
/** The description itself says "hybrid". */
export const FLAG_DESCRIPTION_HYBRID = 8;
/** The posting has no description. */
export const FLAG_NO_DESCRIPTION = 16;
/** The job carries its own audit / impact numbers (legacy per-job AI fields). */
export const FLAG_JOB_AUDIT = 32;
export const FLAG_JOB_IMPACT = 64;
/** The posting has closed: its page answered 404 or 410 at the last page check (PageSignalsStore.isClosedJobPage). */
export const FLAG_CLOSED = 128;
/** A full-time job whose posted pay is far below its country's minimum wage: hidden (MinimumWage.ts hidesForMinimumWage). */
export const FLAG_BELOW_MINIMUM_PAY = 256;

export interface IndexedJobInfo {
  componentName: string;
  jobKey: string;
  rid: number;
  flags: number;
  /** Decoded haystack: JobTokenRecord layout over the search index's vocabulary ids. */
  record: Uint32Array;
  /** Country named in the description (only kept when the job's own location names none). */
  descriptionCountry: string | null;
}

const infoByJob = new WeakMap<ScrapedJob, IndexedJobInfo>();

export function setIndexedJobInfo(job: ScrapedJob, info: IndexedJobInfo): void {
  infoByJob.set(job, info);
}

/** Set only on light jobs (no description loaded). */
export function getIndexedJobInfo(job: ScrapedJob): IndexedJobInfo | undefined {
  return infoByJob.get(job);
}

/** What remote/hybrid detection should read in place of a light job's (missing) description. */
export function indexedDescriptionSignals(job: ScrapedJob): string | undefined {
  const info = infoByJob.get(job);
  if (!info) return undefined;
  return `${info.flags & FLAG_DESCRIPTION_REMOTE ? ' remote' : ''}${info.flags & FLAG_DESCRIPTION_HYBRID ? ' hybrid' : ''}`;
}
