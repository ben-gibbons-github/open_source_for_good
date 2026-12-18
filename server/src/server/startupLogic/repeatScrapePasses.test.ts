import { describe, expect, it, vi } from 'vitest';
import { msUntilNextScrapePass, repeatScrapePasses, scrapePassPauseMs } from './repeatScrapePasses.js';

describe('repeated scrape passes', () => {
  it('pauses 24 hours between passes unless SCRAPE_PASS_PAUSE_MINUTES says otherwise (0 stops them)', () => {
    expect(scrapePassPauseMs({})).toBe(24 * 3_600_000);
    expect(scrapePassPauseMs({ SCRAPE_PASS_PAUSE_MINUTES: '5' })).toBe(5 * 60_000);
    expect(scrapePassPauseMs({ SCRAPE_PASS_PAUSE_MINUTES: '0' })).toBe(0);
    expect(scrapePassPauseMs({ SCRAPE_PASS_PAUSE_MINUTES: 'x' })).toBe(0);
  });

  it('runs a pass after each pause, one at a time, and carries on past a failed one', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    let running = 0;
    let overlapped = false;
    const runPass = vi.fn(async () => {
      running += 1;
      if (running > 1) overlapped = true;
      await new Promise((resolve) => setTimeout(resolve, 5));
      running -= 1;
      if (runPass.mock.calls.length === 2) throw new Error('network down');
    });
    await repeatScrapePasses(runPass, 1, 3);
    expect(runPass).toHaveBeenCalledTimes(3);
    expect(overlapped).toBe(false);
    await repeatScrapePasses(runPass, 0, 3);
    expect(runPass).toHaveBeenCalledTimes(3);
  });

  it('waits out 24 hours from the start of the last pass, across restarts', () => {
    const day = 24 * 3_600_000;
    expect(msUntilNextScrapePass(day, 10 * day, null)).toBe(0);
    expect(msUntilNextScrapePass(day, 10 * day, 10 * day - 3_600_000)).toBe(day - 3_600_000);
    expect(msUntilNextScrapePass(day, 10 * day, 8 * day)).toBe(0);
  });
});
