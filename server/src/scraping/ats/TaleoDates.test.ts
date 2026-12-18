import { describe, expect, it } from 'vitest';
import { withoutFuturePostedDate } from '../db/ScrapedJobsDb.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { mapTaleoRequisition } from './TaleoAPI.js';

const site = { tenant: 'stonybrooku', name: 'Stony Brook University' } as Parameters<typeof mapTaleoRequisition>[0];

describe('posting dates that are closing dates (2026-10-06)', () => {
  it("takes a Taleo row's posting date, not its closing date or a placeholder", () => {
    const row = (column: string[]) => mapTaleoRequisition(site, { jobId: '2504499', contestNo: '2504499', column, locationsColumns: [1] });
    expect(row(['Nurse', 'Stony Brook, NY', 'Sep 30, 2026', 'Oct 26, 2099 11:59 PM'])?.posted).toBe(new Date(Date.parse('Sep 30, 2026')).toISOString());
    expect(row(['Nurse', 'Stony Brook, NY', '2046-01-01'])?.posted).toBeUndefined();
  });

  it('dates a saved job whose posting date is ahead as an undated one', () => {
    const now = Date.parse('2026-10-06T12:00:00Z');
    const job = { name: 'Nurse', posted: '2046-01-01T08:00:00.000Z' } as ScrapedJob;
    expect(withoutFuturePostedDate(job, now).posted).toBe('2026-10-06T12:00:00.000Z');
    const today = { name: 'Nurse', posted: '2026-10-07T03:59:00.000Z' } as ScrapedJob;
    expect(withoutFuturePostedDate(today, now)).toBe(today);
  });
});
