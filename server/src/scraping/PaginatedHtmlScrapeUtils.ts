import type { NormalizedPortalJob } from './PortalIngestionUtils.js';
import { recordScraperUrlTraversal } from './ScrapeDebugTelemetry.js';

const DEFAULT_FETCH_TIMEOUT_MS = 30_000;

export function stripHtmlTags(value: string): string {
  return value.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

export async function fetchHtml(url: string): Promise<string | null> {
  try {
    const response = await fetch(url, {
      method: 'GET',
      signal: AbortSignal.timeout(DEFAULT_FETCH_TIMEOUT_MS),
      headers: {
        Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Cache-Control': 'no-cache',
        Pragma: 'no-cache',
        'User-Agent': 'OpenSourceForGoodBot/1.0 (+https://opensourceforgood.example/sources)',
      },
    });

    if (!response.ok) {
      return null;
    }

    return response.text();
  } catch {
    return null;
  }
}

export interface PaginatedHtmlCollectOptions {
  sourceName: string;
  maxPages: number;
  pageUrl: (page: number) => string;
  parseJobs: (html: string, page: number) => NormalizedPortalJob[];
  hasNextPage?: (html: string, page: number) => boolean;
}

export async function collectPaginatedHtmlJobs(
  options: PaginatedHtmlCollectOptions,
): Promise<NormalizedPortalJob[]> {
  const jobs: NormalizedPortalJob[] = [];
  const seenUrls = new Set<string>();
  const plannedUrlCount = Math.max(1, Number(options.maxPages) || 1);
  let actualUrlCount = 0;
  let stopReason = 'reached-max-pages';

  try {
    for (let page = 1; page <= options.maxPages; page += 1) {
      const url = options.pageUrl(page);
      actualUrlCount += 1;
      const html = await fetchHtml(url);

      if (!html) {
        stopReason = page === 1 ? 'first-page-fetch-failed' : 'page-fetch-failed';
        break;
      }

      const pageJobs = options.parseJobs(html, page);
      if (pageJobs.length === 0) {
        stopReason = 'page-returned-zero-jobs';
        break;
      }

      let added = 0;
      for (const job of pageJobs) {
        if (!job.sourceUrl || seenUrls.has(job.sourceUrl)) {
          continue;
        }
        seenUrls.add(job.sourceUrl);
        jobs.push(job);
        added += 1;
      }

      if (added === 0) {
        stopReason = 'page-produced-no-new-urls';
        break;
      }

      if (options.hasNextPage && !options.hasNextPage(html, page)) {
        stopReason = 'no-next-page-signal';
        break;
      }

      if (page === options.maxPages) {
        stopReason = 'reached-max-pages';
      }
    }
  } catch (error) {
    stopReason = 'scrape-exception';
    throw error;
  } finally {
    recordScraperUrlTraversal({
      sourceName: options.sourceName,
      plannedUrlCount,
      actualUrlCount,
      stopReason,
    });
  }

  return jobs;
}
