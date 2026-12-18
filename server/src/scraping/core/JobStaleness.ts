import type { ScrapedJob } from './ScrapedJob.js';

const DAY_MS = 24 * 60 * 60 * 1000;
const DEFAULT_UNSEEN_DAYS = 45;
const DEFAULT_MAX_POSTING_AGE_DAYS = 60;
const DEFAULT_RECENTLY_SEEN_DAYS = 10;
const DEFAULT_MAX_OPEN_DAYS = 365;

export interface JobStalenessPolicy {
  /** A job no scrape has returned for this long is assumed closed. */
  unseenAfterMs: number;
  /** Postings older than this are dropped unless a recent scrape still returned them. */
  maxPostingAgeMs: number;
  recentlySeenMs: number;
  /** Hard cap: ATS boards keep zombie postings (e.g. 2019 grad programmes) listed for years. */
  maxOpenMs: number;
}

function readDays(name: string, fallback: number): number {
  const value = Number(process.env[name]);
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

/** Null when eviction is switched off with STALE_JOB_EVICTION=0. */
export function getJobStalenessPolicy(): JobStalenessPolicy | null {
  const toggle = String(process.env.STALE_JOB_EVICTION ?? '').trim().toLowerCase();
  if (['0', 'false', 'off', 'no'].includes(toggle)) {
    return null;
  }
  return {
    unseenAfterMs: readDays('SCRAPED_JOB_UNSEEN_DAYS', DEFAULT_UNSEEN_DAYS) * DAY_MS,
    maxPostingAgeMs: readDays('SCRAPED_JOB_MAX_POSTING_AGE_DAYS', DEFAULT_MAX_POSTING_AGE_DAYS) * DAY_MS,
    recentlySeenMs: readDays('SCRAPED_JOB_RECENTLY_SEEN_DAYS', DEFAULT_RECENTLY_SEEN_DAYS) * DAY_MS,
    maxOpenMs: readDays('SCRAPED_JOB_MAX_OPEN_DAYS', DEFAULT_MAX_OPEN_DAYS) * DAY_MS,
  };
}

/**
 * How long a job can go without any scrape returning it before it counts as stale. Stale jobs stay
 * searchable (SEARCH_BACKEND=index) — they can lead people to good companies — but get a freshness
 * score of zero and a "stale" warning.
 */
export function getUnseenStaleAfterMs(): number {
  // Read per call so tests and config changes apply, but cheaply: searches ask for every job.
  const raw = process.env.SCRAPED_JOB_UNSEEN_DAYS;
  if (raw !== unseenDaysRaw || unseenAfterMs === 0) {
    unseenDaysRaw = raw;
    unseenAfterMs = readDays('SCRAPED_JOB_UNSEEN_DAYS', DEFAULT_UNSEEN_DAYS) * DAY_MS;
  }
  return unseenAfterMs;
}

let unseenDaysRaw: string | undefined;
let unseenAfterMs = 0;

export function isUnseenStale(lastSeenAtMs: number, nowMs = Date.now()): boolean {
  return nowMs - lastSeenAtMs > getUnseenStaleAfterMs();
}

function getPostedAtMs(job: ScrapedJob): number | null {
  const posted = job.posted instanceof Date ? job.posted.getTime() : Date.parse(String(job.posted ?? ''));
  return Number.isFinite(posted) ? posted : null;
}

/**
 * Rows are never deleted when a posting closes, so the pool used to grow with
 * dead listings. A job counts as stale when no scrape has returned it for a
 * while, or when it's old and hasn't been re-confirmed recently. Full-board
 * sources (ATS) re-confirm open roles every run, so long-open roles survive.
 */
export function isStaleScrapedJob(
  job: ScrapedJob,
  lastSeenAtMs: number,
  policy: JobStalenessPolicy,
  nowMs = Date.now(),
): boolean {
  const unseenForMs = nowMs - lastSeenAtMs;
  if (unseenForMs > policy.unseenAfterMs) {
    return true;
  }

  const postedAtMs = getPostedAtMs(job);
  if (postedAtMs === null || postedAtMs > nowMs) {
    return false;
  }
  const postingAgeMs = nowMs - postedAtMs;
  if (postingAgeMs > policy.maxOpenMs) {
    return true;
  }
  return postingAgeMs > policy.maxPostingAgeMs && unseenForMs > policy.recentlySeenMs;
}
