import type { Socket } from 'socket.io';

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import type { RankedJobWrapper, ScoreWeights } from '../../searching/SearchInterfaces.js';
import type { EmployerImpactCategory } from '../../searching/EmployerImpactCategory.js';
import { rankSearchResults } from '../../searching/searchMain/ranking.js';
import { hydrateWrappers } from '../../searchIndex/indexedJobs.js';
import { findIndexedJobByUrl, isIndexServing } from '../../searchIndex/indexServer.js';
import { isRedFlagHidden } from '../../searching/scorecard/RedFlagHiding.js';
import {
  callbackRateLimitError,
  consumeLeakyBucket,
  emitRateLimitError,
} from '../rateLimit/RateLimit.js';
import { MAX_RESUME_CHARS } from '../../searching/searchMain/helpers.js';

export interface JobGetPayload {
  sourceUrl?: string;
  resumeText?: string;
  scoreWeights?: ScoreWeights;
  prioritizedEmployerImpactCategory?: EmployerImpactCategory | null;
}

interface JobGetResponse {
  result: RankedJobWrapper | null;
  error?: string;
}

interface RegisterJobGetSocketOnOptions {
  socket: Socket;
  getJobs: () => ScrapedJob[];
}

/**
 * Fetches a single job by its source_url — used when a user follows a direct link
 * ("#/jobs?job=<source_url>") and the job isn't in the current search results. Bypasses the
 * search/eligibility pipeline entirely; the job is still run through the regular ranking so its
 * scores match what Discover would show for the same resume/location/weights.
 */
export function registerJobGetSocketOn(options: RegisterJobGetSocketOnOptions): void {
  const { socket, getJobs } = options;

  socket.on('job:get', async (payload: JobGetPayload, callback?: (response: JobGetResponse) => void) => {
    if (!consumeLeakyBucket(socket.id, 'job:get')) {
      emitRateLimitError(socket, 'job:get');
      callbackRateLimitError(callback, { result: null, error: 'Rate limit exceeded for job lookup' });
      return;
    }

    try {
      const sourceUrl = String(payload?.sourceUrl ?? '').trim();
      const job = !sourceUrl
        ? undefined
        : isIndexServing()
          ? findIndexedJobByUrl(sourceUrl) ?? undefined
          : getJobs().find((candidate) => String(candidate.source_url ?? '').trim() === sourceUrl);
      // A direct link to a job of an employer with serious red flags finds nothing on the live site (RedFlagHiding.ts).
      if (!job || isRedFlagHidden(job.scrapedEmployer?.name ?? job.company_name) || isRedFlagHidden(job.company_name)) {
        callback?.({ result: null, error: 'Job not found' });
        return;
      }

      const resumeText = typeof payload.resumeText === 'string' ? payload.resumeText.slice(0, MAX_RESUME_CHARS) : '';
      const { sortedByUserRatingWrappers } = rankSearchResults({
        preFilteredJobs: [job],
        searchPayload: {
          scoreWeights: payload.scoreWeights,
          prioritizedEmployerImpactCategory: payload.prioritizedEmployerImpactCategory,
        },
        logFlags: {},
        resumeText,
        debugEnabled: false,
        userRatingMode: 'none',
        companyRatingMap: new Map(),
      });

      callback?.({ result: hydrateWrappers(sortedByUserRatingWrappers.slice(0, 1))[0] ?? null });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      console.error(`Job lookup failed: ${message}`);
      callback?.({ result: null, error: 'Job lookup failed' });
    }
  });
}
