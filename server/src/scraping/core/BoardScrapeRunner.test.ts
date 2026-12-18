import { describe, expect, it, vi } from 'vitest';

import { scrapeBoards } from './BoardScrapeRunner.js';
import { HttpStatusError, type NormalizedPortalJob } from './PortalIngestionUtils.js';
import { isStreamedJobs, runWithScrapeRunContext, scrapedJobCount } from './ScrapeRunContext.js';

function portalJob(board: string, index = 0): NormalizedPortalJob {
  return { title: `Engineer ${index}`, company: board, sourceUrl: `https://example.com/${board}/${index}` };
}

describe('scrapeBoards', () => {
  it('fetches every board concurrently and counts missing boards without failing the run', async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const jobs = await scrapeBoards({
      source: 'Example',
      boards: ['a', 'b', 'gone', 'c'],
      concurrency: 3,
      fetchBoard: async (board) => {
        inFlight += 1;
        maxInFlight = Math.max(maxInFlight, inFlight);
        await new Promise((resolve) => setTimeout(resolve, 5));
        inFlight -= 1;
        if (board === 'gone') throw new HttpStatusError(404, `https://example.com/${board}`);
        return [portalJob(board)];
      },
    });

    expect(jobs.map((job) => job.company_name).sort()).toEqual(['a', 'b', 'c']);
    expect(jobs.every((job) => job.source === 'Example')).toBe(true);
    expect(maxInFlight).toBeGreaterThan(1);
  });

  it('tries a board once more at the end after a passing failure (a page cut off, a server error), then counts it failed', async () => {
    const tries: string[] = [];
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const jobs = await scrapeBoards({
      source: 'Example',
      boards: ['stripe', 'flaky', 'broken', 'calm'],
      concurrency: 1,
      fetchBoard: async (board) => {
        tries.push(board);
        const first = tries.filter((tried) => tried === board).length === 1;
        if (board === 'stripe' && first) throw new TypeError('Body is unusable: Body has already been read');
        if (board === 'flaky' && first) throw new HttpStatusError(502, `https://example.com/${board}`);
        if (board === 'broken') throw new HttpStatusError(500, `https://example.com/${board}`);
        return [portalJob(board)];
      },
    });
    expect(tries).toEqual(['stripe', 'flaky', 'broken', 'calm', 'stripe', 'flaky', 'broken']);
    expect(jobs.map((job) => job.company_name).sort()).toEqual(['calm', 'flaky', 'stripe']);
  });

  it('names a board still running after two minutes', async () => {
    vi.useFakeTimers();
    try {
      const warnings: string[] = [];
      vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => { warnings.push(args.join(' ')); });
      let release: () => void = () => undefined;
      const walk = scrapeBoards({
        source: 'Example', boards: ['stuck'], concurrency: 1,
        fetchBoard: () => new Promise((resolve) => { release = () => resolve([portalJob('stuck')]); }),
      });
      await vi.advanceTimersByTimeAsync(121_000);
      expect(warnings.some((line) => line.includes('board stuck still running after 120s'))).toBe(true);
      release();
      await vi.runAllTimersAsync();
      expect((await walk).map((job) => job.company_name)).toEqual(['stuck']);
    } finally {
      vi.useRealTimers();
    }
  });

  it('keeps one copy of a posting two boards list (duplicateKey)', async () => {
    const jobs = await scrapeBoards({
      source: 'Example',
      boards: ['first', 'second'],
      concurrency: 1,
      fetchBoard: async (board) => [
        { title: 'Cook', company: 'Plum Market', sourceUrl: `https://example.com/${board}?jobId=1` },
        { title: 'Baker', company: 'Plum Market', sourceUrl: `https://example.com/${board}?jobId=${board}-only` },
      ],
      duplicateKey: (job) => `${job.company}|${/jobId=([^&]+)/.exec(job.sourceUrl)?.[1]}`,
    });

    expect(jobs.map((job) => job.source_url).sort()).toEqual([
      'https://example.com/first?jobId=1', 'https://example.com/first?jobId=first-only', 'https://example.com/second?jobId=second-only',
    ]);
  });

  it('hands jobs back incrementally and stops at the component deadline', async () => {
    const partials: string[] = [];
    const context = {
      componentName: 'Example',
      // Already inside the 20s safety margin: only boards started before the check run.
      deadlineMs: Date.now() + 20_050,
      httpCacheTtlMs: null,
      incompleteReason: undefined as string | undefined,
      onPartialJobs: (jobs: Array<{ source_url: string }>) => {
        partials.push(...jobs.map((job) => job.source_url));
      },
    };

    const fetchBoard = vi.fn(async (board: string) => {
      await new Promise((resolve) => setTimeout(resolve, 30));
      return [portalJob(board)];
    });

    const jobs = await runWithScrapeRunContext(context, () => scrapeBoards({
      source: 'Example',
      boards: Array.from({ length: 50 }, (_, index) => `board-${index}`),
      concurrency: 2,
      flushIntervalMs: 1_000,
      fetchBoard,
    }));

    expect(fetchBoard.mock.calls.length).toBeLessThan(50);
    expect(jobs.length).toBe(fetchBoard.mock.calls.length);
    expect(partials.sort()).toEqual(jobs.map((job) => job.source_url).sort());
    expect(context.incompleteReason).toMatch(/^deadline/);
  });

  it('keeps no jobs when the run saves them as it goes: every job goes out as a partial, the result is their count', async () => {
    const partials: string[] = [];
    const context = {
      componentName: 'Example',
      deadlineMs: Date.now() + 600_000,
      httpCacheTtlMs: null,
      incompleteReason: undefined as string | undefined,
      streaming: true,
      onPartialJobs: (jobs: Array<{ source_url: string }>) => {
        partials.push(...jobs.map((job) => job.source_url));
      },
    };
    const boards = Array.from({ length: 12 }, (_, index) => `board-${index}`);
    const fetchBoard = async (board: string) => [portalJob(board, 0), portalJob(board, 1)];

    const streamed = await runWithScrapeRunContext(context, () => scrapeBoards({ source: 'Example', boards, concurrency: 3, fetchBoard }));
    expect(isStreamedJobs(streamed)).toBe(true);
    expect(streamed).toHaveLength(0);
    expect(scrapedJobCount(streamed)).toBe(24);
    expect(new Set(partials).size).toBe(24);

    // stream: false keeps every job (OracleRecruiting), and so does a run that doesn't save as it goes.
    const kept = await runWithScrapeRunContext({ ...context, onPartialJobs: () => undefined }, () =>
      scrapeBoards({ source: 'Example', boards, concurrency: 3, fetchBoard, stream: false }));
    expect(isStreamedJobs(kept)).toBe(false);
    expect(kept).toHaveLength(24);
    const plain = await runWithScrapeRunContext({ ...context, streaming: false, onPartialJobs: () => undefined }, () =>
      scrapeBoards({ source: 'Example', boards, concurrency: 3, fetchBoard }));
    expect(scrapedJobCount(plain)).toBe(24);
    expect(plain).toHaveLength(24);
  });
});
