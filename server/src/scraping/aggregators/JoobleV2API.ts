import type { ScrapedJob } from '../core/ScrapedJob.js';
import { remoteFromText } from '../core/remoteFromText.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { capKeywords, getSharedJobTitleKeywords } from '../core/SharedJobTitleKeywords.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { readScrapeCursor, takeRotatingSlice, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import { scrapeLog } from '../core/ScrapeLog.js';

const JOOBLE_PUBLISHER_API_BASE = 'https://jooble.org/api';
const DEFAULT_MAX_KEYWORDS = 5_000;
const DEFAULT_MAX_PAGES = 2;
const DEFAULT_RESULTS_PER_PAGE = 100;
const DEFAULT_MAX_DAYS_OLD = 7;
const DEFAULT_MAX_REQUESTS_PER_RUN = 400;
const KEYWORD_CURSOR = 'jooble-v2-keyword';

interface JoobleV2Job {
  title?: string;
  company?: string;
  location?: string;
  type?: string;
  link?: string;
  description?: string;
  snippet?: string;
  updated?: string;
  salary?: string;
  source?: string;
}

interface JoobleV2Response {
  jobs?: JoobleV2Job[];
}

function mapJoobleV2Job(job: JoobleV2Job, keyword: string): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const sourceUrl = String(job.link ?? '').trim();
  if (!title || !sourceUrl) return null;

  const location = String(job.location ?? 'Unknown').trim() || 'Unknown';
  const description = String(job.description ?? job.snippet ?? '').trim();
  return {
    title,
    company: String(job.company ?? 'Jooble Employer').trim() || 'Jooble Employer',
    location,
    remote: remoteFromText(title, description, location),
    type: String(job.type ?? 'Unknown').trim() || 'Unknown',
    sourceUrl,
    posted: String(job.updated ?? '').trim() || undefined,
    description,
    ...postedSalaryFromText(job.salary, location),
    tags: ['JoobleV2', keyword],
    meta: metaPairs('via', job.source ?? ''),
  };
}

export async function fetchAllJoobleV2Jobs(): Promise<ScrapedJob[]> {
  const apiKey = String(process.env.JOOBLE_V2_API_KEY ?? '').trim();
  if (!apiKey) {
    scrapeLog.info('[JoobleV2] Skipping: set JOOBLE_V2_API_KEY to enable publisher API ingestion.');
    return [];
  }

  const configuredKeywords = parseCsvEnv(process.env.JOOBLE_V2_KEYWORDS);
  const keywords = capKeywords(
    configuredKeywords.length > 0
      ? configuredKeywords
      : getSharedJobTitleKeywords(['software engineer', 'data analyst']),
    Math.max(1, Number(process.env.JOOBLE_V2_MAX_KEYWORDS || DEFAULT_MAX_KEYWORDS)),
  );
  const maxPages = Math.max(1, Number(process.env.JOOBLE_V2_MAX_PAGES || DEFAULT_MAX_PAGES));
  const maxRequests = Math.max(1, Number(process.env.JOOBLE_V2_MAX_REQUESTS_PER_RUN || DEFAULT_MAX_REQUESTS_PER_RUN));
  const maxDaysOld = Math.max(1, Number(process.env.JOOBLE_V2_MAX_DAYS_OLD || DEFAULT_MAX_DAYS_OLD));
  const createdFrom = new Date(Date.now() - maxDaysOld * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
  const normalized = new Map<string, NormalizedPortalJob>();
  let rateLimited = false;
  let requestsUsed = 0;
  let keywordsDone = 0;
  let stopReason: string | null = null;
  // Rotate through the keyword list across runs instead of always starting at the top.
  const keywordCursor = await readScrapeCursor(KEYWORD_CURSOR);

  for (const keyword of takeRotatingSlice(keywords, keywordCursor, maxRequests)) {
    if (rateLimited || stopReason) break;
    for (let page = 1; page <= maxPages; page += 1) {
      if (requestsUsed >= maxRequests) {
        stopReason = 'request-budget';
        break;
      }
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        break;
      }
      try {
        const response = await scraperFetch(`${JOOBLE_PUBLISHER_API_BASE}/${encodeURIComponent(apiKey)}`, {
          method: 'POST',
          signal: AbortSignal.timeout(25_000),
          headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          body: JSON.stringify({ keywords: keyword, page: String(page), ResultOnPage: DEFAULT_RESULTS_PER_PAGE, datecreatedfrom: createdFrom }),
        });
        if (!response.ok) {
          if (response.status === 403 || response.status === 429) {
            rateLimited = true;
            scrapeLog.warn('[JoobleV2] Publisher API rate limited; stopping the entire scrape.');
          } else {
            scrapeLog.warn(`[JoobleV2] HTTP ${response.status} for keyword "${keyword}" page ${page}.`);
          }
          break;
        }

        if (!response.fromCache) requestsUsed += 1;
        const payload = await response.json() as JoobleV2Response;
        const jobs = Array.isArray(payload.jobs) ? payload.jobs : [];
        const pageJobs: NormalizedPortalJob[] = [];
        for (const job of jobs) {
          const mapped = mapJoobleV2Job(job, keyword);
          if (mapped) {
            pageJobs.push(mapped);
            normalized.set(mapped.sourceUrl, mapped);
          }
        }
        recordPageJobCount({
          sourceName: 'JoobleV2',
          query: `keyword=${keyword}`,
          page,
          jobsFound: pageJobs.length,
          sourceUrls: pageJobs.map((job) => job.sourceUrl),
        });
        await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('JoobleV2', pageJobs));
        if (jobs.length < DEFAULT_RESULTS_PER_PAGE) break;
      } catch (error) {
        if (isRateLimitedScrapeError(error)) {
          rateLimited = true;
          scrapeLog.warn('[JoobleV2] Publisher API rate limited; stopping the entire scrape.');
        } else {
          scrapeLog.warn(`[JoobleV2] Failed keyword "${keyword}" page ${page}:`, String(error));
        }
        break;
      }
    }
    if (!rateLimited && !stopReason) keywordsDone += 1;
  }

  if (keywords.length > 0) {
    await writeScrapeCursor(KEYWORD_CURSOR, (keywordCursor + keywordsDone) % keywords.length);
  }
  if (rateLimited || stopReason === 'deadline') {
    reportScrapeIncomplete(rateLimited ? 'rate-limited' : 'deadline');
  }

  scrapeLog.info(`[JoobleV2] Fetched ${normalized.size} unique jobs from ${keywordsDone} keyword(s), ${requestsUsed} API request(s) (created since ${createdFrom}).`);
  return normalizeJobsWithCoordinates('JoobleV2', Array.from(normalized.values()));
}