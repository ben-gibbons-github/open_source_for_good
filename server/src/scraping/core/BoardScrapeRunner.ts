import type { ScrapedJob } from './ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, type NormalizedPortalJob } from './PortalIngestionUtils.js';
import { describeSlowRequests, getHostRateLimitRemainingMs, isRateLimitedScrapeError } from './httpCache/ScraperHttpCache.js';
import { emitPartialScrapedJobs, getScrapeDeadlineMs, isStreamingScrape, reportScrapeIncomplete, runTreating403AsPerResource, streamedJobs } from './ScrapeRunContext.js';
import { recordPageJobCount } from './ScrapeDebugTelemetry.js';
import { scrapeLog } from './ScrapeLog.js';

const DEFAULT_CONCURRENCY = 8;
const DEFAULT_MAX_RATE_LIMIT_PAUSES = 3;
const DEFAULT_RATE_LIMIT_FALLBACK_WAIT_MS = 30_000;
const DEFAULT_FLUSH_INTERVAL_MS = 15_000;
const MAX_LOGGED_FAILURES = 15;
const PROGRESS_LOG_INTERVAL_MS = 60_000;
// A board still being fetched after this long is named in the log (2026-10-08: Greenhouse's walk stopped making progress
// after every restart, around its 1,000th to 4,000th board, with no request open and no error).
const SLOW_BOARD_MS = 120_000;

export interface BoardScrapeOptions<Board> {
  /** Component/source name stamped on the resulting jobs. */
  source: string;
  boards: Board[];
  fetchBoard: (board: Board) => Promise<NormalizedPortalJob[]>;
  describeBoard?: (board: Board) => string;
  concurrency?: number;
  /** Pause each worker this long after every board (politeness for hosts that throttle). */
  requestDelayMs?: number;
  /** After this many host cooldowns the platform clearly wants us gone for now. */
  maxRateLimitPauses?: number;
  flushIntervalMs?: number;
  /**
   * Jobs sharing this key are one posting listed on several boards (an ADP client with two career centers): the first
   * board's copy is kept this run. null: always kept.
   */
  duplicateKey?: (job: NormalizedPortalJob) => string | null;
  /**
   * When the run saves jobs as they're handed back (isStreamingScrape), keep none: return streamedJobs(count). Default
   * true; false for a caller that needs every job at the end (OracleRecruiting keeps one site's copy of a requisition).
   */
  stream?: boolean;
}

export interface BoardScrapeStats {
  boards: number;
  attempted: number;
  withJobs: number;
  empty: number;
  notFound: number;
  failed: number;
  /** Boards tried once more at the end of the walk after a passing failure (isPassingFailure). */
  triedAgain: number;
  rateLimitPauses: number;
  jobs: number;
  stopReason: 'completed' | 'deadline' | 'rate-limited';
  durationMs: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
}

function isMissingBoardError(error: unknown): boolean {
  return error instanceof HttpStatusError && [401, 403, 404, 410].includes(error.status);
}

/**
 * A failure that says nothing about the board: a server error, a dropped connection, a timeout, or a page cut off part way
 * ("Body is unusable": the request's time ran out while it downloaded, mostly while the server was busy, 2026-10-08:
 * Stripe's, Airbnb's and Datadog's boards at the start of every pass). Such a board is tried once more at the end.
 */
function isPassingFailure(error: unknown): boolean {
  if (error instanceof HttpStatusError) return error.status >= 500;
  const { name, message } = (error ?? {}) as { name?: string; message?: string };
  return name === 'TimeoutError' || /Body is unusable|fetch failed|terminated|ECONNRESET|socket hang up|aborted due to timeout/i.test(String(message ?? error));
}

/**
 * Fetches many per-company ATS boards with bounded concurrency. Jobs are handed
 * back incrementally (so a timeout keeps what was fetched), the run stops
 * cleanly before the component deadline, and host cooldowns pause every worker
 * instead of burning through the queue with instant failures.
 */
export async function scrapeBoards<Board>(options: BoardScrapeOptions<Board>): Promise<ScrapedJob[]> {
  const { source, boards, fetchBoard } = options;
  const describeBoard = options.describeBoard ?? ((board: Board) => String(board));
  const concurrency = Math.max(1, Math.min(64, Math.round(options.concurrency ?? DEFAULT_CONCURRENCY)));
  const maxRateLimitPauses = Math.max(0, options.maxRateLimitPauses ?? DEFAULT_MAX_RATE_LIMIT_PAUSES);
  const flushIntervalMs = Math.max(1_000, options.flushIntervalMs ?? DEFAULT_FLUSH_INTERVAL_MS);
  // Both adapt after a rate limit: fewer workers, longer gaps.
  let activeWorkers = concurrency;
  let requestDelayMs = Math.max(0, options.requestDelayMs ?? 0);

  const startedAtMs = Date.now();
  // Streaming, every job goes out through flush() and only the count stays (2026-10-07: Workday's ~1M jobs were held
  // here, normalized again at the end, and kept a third time by the runner).
  const streaming = options.stream !== false && isStreamingScrape();
  const collected: NormalizedPortalJob[] = [];
  let jobCount = 0;
  const seenKeys = new Set<string>();
  const firstCopies = (jobs: NormalizedPortalJob[]): NormalizedPortalJob[] => {
    if (!options.duplicateKey) return jobs;
    return jobs.filter((job) => {
      const key = options.duplicateKey!(job);
      if (!key) return true;
      if (seenKeys.has(key)) return false;
      seenKeys.add(key);
      return true;
    });
  };
  let pending: NormalizedPortalJob[] = [];
  let lastFlushAtMs = startedAtMs;
  let lastProgressLogAtMs = startedAtMs;
  let nextIndex = 0;
  const retryQueue: Board[] = [];
  let pausedUntilMs = 0;
  let stopReason: BoardScrapeStats['stopReason'] | null = null;
  const stats: Omit<BoardScrapeStats, 'stopReason' | 'durationMs' | 'jobs'> = {
    boards: boards.length,
    attempted: 0,
    withJobs: 0,
    empty: 0,
    notFound: 0,
    failed: 0,
    triedAgain: 0,
    rateLimitPauses: 0,
  };

  const logProgress = (): void => {
    if (Date.now() - lastProgressLogAtMs < PROGRESS_LOG_INTERVAL_MS) return;
    lastProgressLogAtMs = Date.now();
    scrapeLog.info(
      `progress ${stats.attempted}/${boards.length} boards, ${jobCount} jobs,` +
      ` ${Math.round((Date.now() - startedAtMs) / 1000)}s elapsed`,
    );
  };

  const flush = async (force: boolean): Promise<void> => {
    if (pending.length === 0 || (!force && Date.now() - lastFlushAtMs < flushIntervalMs)) {
      return;
    }
    const batch = pending;
    pending = [];
    lastFlushAtMs = Date.now();
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates(source, batch));
  };

  // Boards to try once more when the rest are done (isPassingFailure).
  const lastTries: Board[] = [];
  const triedAgain = new Set<Board>();
  const takeNextBoard = (): Board | undefined => {
    if (retryQueue.length > 0) return retryQueue.shift();
    return nextIndex < boards.length ? boards[nextIndex++] : lastTries.shift();
  };

  const handleRateLimit = (board: Board, url: string): void => {
    retryQueue.push(board);
    const nowMs = Date.now();
    if (nowMs < pausedUntilMs) {
      // Other in-flight requests hit the same cooldown; count it once.
      return;
    }
    stats.rateLimitPauses += 1;
    const waitMs = getHostRateLimitRemainingMs(url) || DEFAULT_RATE_LIMIT_FALLBACK_WAIT_MS;
    const deadlineMs = getScrapeDeadlineMs();
    if (stats.rateLimitPauses > maxRateLimitPauses || (deadlineMs !== null && nowMs + waitMs >= deadlineMs)) {
      stopReason = 'rate-limited';
      return;
    }
    activeWorkers = Math.max(1, Math.floor(activeWorkers / 2));
    requestDelayMs = Math.max(250, requestDelayMs * 2);
    scrapeLog.warn(
      `host cooling down; pausing all workers for ${Math.round(waitMs / 1000)}s` +
      ` (pause ${stats.rateLimitPauses}/${maxRateLimitPauses}), then resuming with ${activeWorkers} worker(s) and ${requestDelayMs}ms spacing.`,
    );
    pausedUntilMs = nowMs + waitMs;
  };

  const worker = async (workerIndex: number): Promise<void> => {
    while (!stopReason && workerIndex < activeWorkers) {
      const deadlineMs = getScrapeDeadlineMs();
      if (deadlineMs !== null && Date.now() >= deadlineMs) {
        stopReason = 'deadline';
        return;
      }

      const pauseMs = pausedUntilMs - Date.now();
      if (pauseMs > 0) {
        await sleep(deadlineMs === null ? pauseMs : Math.min(pauseMs, deadlineMs - Date.now()));
        continue;
      }

      const board = takeNextBoard();
      if (board === undefined) {
        return;
      }

      stats.attempted += 1;
      const boardStartedMs = Date.now();
      const slow = setTimeout(() => {
        const requests = describeSlowRequests(source, 60_000);
        scrapeLog.warn(`board ${describeBoard(board)} still running after ${Math.round((Date.now() - boardStartedMs) / 1000)}s; `
          + (requests.length > 0 ? `${requests.length} request(s) over a minute: ${requests.slice(0, 3).join(' | ')}` : 'no request of this source over a minute'));
      }, SLOW_BOARD_MS);
      slow.unref?.();
      try {
        const jobs = firstCopies(await runTreating403AsPerResource(() => fetchBoard(board)));
        recordPageJobCount({
          sourceName: source,
          query: describeBoard(board),
          page: 1,
          jobsFound: jobs.length,
          sourceUrls: jobs.map((job) => job.sourceUrl),
        });
        if (jobs.length > 0) {
          stats.withJobs += 1;
          jobCount += jobs.length;
          if (!streaming) for (const job of jobs) collected.push(job);
          for (const job of jobs) pending.push(job);
        } else {
          stats.empty += 1;
        }
      } catch (error) {
        if (isRateLimitedScrapeError(error)) {
          stats.attempted -= 1;
          handleRateLimit(board, error.url);
          continue;
        }
        if (isMissingBoardError(error)) {
          stats.notFound += 1;
        } else if (isPassingFailure(error) && !triedAgain.has(board)) {
          triedAgain.add(board);
          lastTries.push(board);
          stats.attempted -= 1;
          stats.triedAgain += 1;
        } else {
          stats.failed += 1;
          if (stats.failed <= MAX_LOGGED_FAILURES) {
            scrapeLog.warn(`failed board ${describeBoard(board)}: ${String(error)}`);
          }
        }
      } finally {
        clearTimeout(slow);
      }

      logProgress();
      await flush(false);
      if (requestDelayMs > 0) {
        await sleep(requestDelayMs);
      }
    }
  };

  await Promise.all(Array.from({ length: Math.min(concurrency, Math.max(1, boards.length)) }, (_, index) => worker(index)));
  await flush(true);

  const summary: BoardScrapeStats = {
    ...stats,
    jobs: jobCount,
    stopReason: stopReason ?? 'completed',
    durationMs: Date.now() - startedAtMs,
  };
  const skipped = boards.length - summary.attempted;
  if (summary.stopReason !== 'completed') {
    reportScrapeIncomplete(`${summary.stopReason} after ${summary.attempted}/${summary.boards} boards`);
  } else if (summary.failed > Math.max(MAX_LOGGED_FAILURES, summary.attempted * 0.1)) {
    // Mostly network errors (not missing boards): don't mark fresh, retry next startup.
    reportScrapeIncomplete(`${summary.failed}/${summary.attempted} boards failed`);
  }
  scrapeLog.info(
    `stop=${summary.stopReason} boards=${summary.boards} attempted=${summary.attempted}` +
    ` withJobs=${summary.withJobs} empty=${summary.empty} notFound=${summary.notFound} failed=${summary.failed} triedAgain=${summary.triedAgain}` +
    ` skipped=${skipped} rateLimitPauses=${summary.rateLimitPauses} jobs=${summary.jobs} took=${Math.round(summary.durationMs / 1000)}s`,
  );

  return streaming ? streamedJobs(jobCount) : normalizeJobsWithCoordinates(source, collected);
}
