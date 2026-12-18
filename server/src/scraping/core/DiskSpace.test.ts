import { afterEach, describe, expect, it } from 'vitest';
import { freeDiskBytes, isDiskNearlyFull, resetDiskSpaceCheck } from './DiskSpace.js';
import { isScrapeDeadlineReached } from './ScrapeRunContext.js';

describe('disk space guard', () => {
  afterEach(() => {
    delete process.env.MIN_FREE_DISK_GB;
    resetDiskSpaceCheck();
  });

  it('reads free space', () => {
    expect(freeDiskBytes()).toBeGreaterThan(0);
  });

  it('stops scraping below the floor, and can be turned off', () => {
    process.env.MIN_FREE_DISK_GB = String(1e9);
    resetDiskSpaceCheck();
    expect(isDiskNearlyFull()).toBe(true);
    expect(isScrapeDeadlineReached()).toBe(true);
    process.env.MIN_FREE_DISK_GB = '0';
    resetDiskSpaceCheck();
    expect(isDiskNearlyFull()).toBe(false);
    expect(isScrapeDeadlineReached()).toBe(false);
  });
});
