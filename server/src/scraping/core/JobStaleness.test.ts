import { describe, expect, it } from 'vitest';

import { isStaleScrapedJob, type JobStalenessPolicy } from './JobStaleness.js';
import type { ScrapedJob } from './ScrapedJob.js';

const DAY_MS = 24 * 60 * 60 * 1000;
const NOW = Date.parse('2026-09-26T00:00:00Z');
const policy: JobStalenessPolicy = {
  unseenAfterMs: 45 * DAY_MS,
  maxPostingAgeMs: 60 * DAY_MS,
  recentlySeenMs: 10 * DAY_MS,
  maxOpenMs: 365 * DAY_MS,
};

function postedDaysAgo(days: number): ScrapedJob {
  return { posted: new Date(NOW - days * DAY_MS).toISOString() } as ScrapedJob;
}

describe('isStaleScrapedJob', () => {
  it('drops jobs no scrape has returned for longer than the unseen window', () => {
    expect(isStaleScrapedJob(postedDaysAgo(5), NOW - 46 * DAY_MS, policy, NOW)).toBe(true);
  });

  it('keeps an old posting that the last scrape still returned (long-open ATS role)', () => {
    expect(isStaleScrapedJob(postedDaysAgo(200), NOW - 1 * DAY_MS, policy, NOW)).toBe(false);
  });

  it('drops years-old zombie postings even when the ATS still lists them', () => {
    expect(isStaleScrapedJob(postedDaysAgo(2_000), NOW - 1 * DAY_MS, policy, NOW)).toBe(true);
  });

  it('drops an old posting that has not been re-confirmed recently', () => {
    expect(isStaleScrapedJob(postedDaysAgo(90), NOW - 20 * DAY_MS, policy, NOW)).toBe(true);
  });

  it('keeps recent postings and ones with unparseable dates', () => {
    expect(isStaleScrapedJob(postedDaysAgo(10), NOW - 20 * DAY_MS, policy, NOW)).toBe(false);
    expect(isStaleScrapedJob({ posted: 'Posted recently' } as ScrapedJob, NOW - 20 * DAY_MS, policy, NOW)).toBe(false);
  });
});
