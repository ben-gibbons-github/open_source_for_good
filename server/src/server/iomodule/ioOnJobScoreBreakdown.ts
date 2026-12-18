import type { Socket } from 'socket.io';

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import { getJobFreshnessScore } from '../../searching/SearchFreshness.js';
import { calculateResumeScore } from '../../searching/SearchResumeMatch.js';
import { findIndexedJobByUrl, isIndexServing } from '../../searchIndex/indexServer.js';
import { getSearchIndex } from '../../searchIndex/searchIndexRuntime.js';
import { explainIndexedResume, type ResumeScoreExplanation } from '../../searchIndex/indexedResumeScore.js';
import { rememberedStretch, stretchScore } from '../../searching/searchMain/resumeStretch.js';
import { isRedFlagHidden } from '../../searching/scorecard/RedFlagHiding.js';
import { callbackRateLimitError, consumeLeakyBucket, emitRateLimitError } from '../rateLimit/RateLimit.js';
import { MAX_RESUME_CHARS } from '../../searching/searchMain/helpers.js';

/**
 * How one job's Resume and Fresh scores were worked out, for the job tray (2026-10-17, the owner: "make
 * total, resume and fresh clickable. If you click any of them, it opens a tray below the scores that
 * show how that score was calculated with breakdowns"). Asked for when a score is clicked, so searches carry nothing more;
 * the same functions the ranking calls, on the visitor's résumé. The total's parts come with the search
 * (RankedJobWrapper.totalParts).
 */
export interface JobScoreBreakdown {
  /** stretch: the factor the last search with this résumé lifted its scores by (searchMain/resumeStretch.ts); 1 when none. */
  resume: { score: number; hasResume: boolean; explanation?: ResumeScoreExplanation; stretch?: number; beforeStretch?: number };
  fresh: { score: number; posted: string | null; daysAgo: number | null; stale: boolean };
}

export function registerJobScoreBreakdownSocketOn({ socket, getJobs }: { socket: Socket; getJobs: () => ScrapedJob[] }): void {
  socket.on('job:scoreBreakdown', async (
    payload: { sourceUrl?: string; resumeText?: string },
    callback?: (response: { result: JobScoreBreakdown | null; error?: string }) => void,
  ) => {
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
      if (!job || isRedFlagHidden(job.scrapedEmployer?.name ?? job.company_name) || isRedFlagHidden(job.company_name)) {
        callback?.({ result: null, error: 'Job not found' });
        return;
      }
      callback?.({ result: await scoreBreakdown(job, payload) });
    } catch (error) {
      console.error(`Job score breakdown failed: ${error instanceof Error ? error.message : String(error)}`);
      callback?.({ result: null, error: 'Failed to work out the scores' });
    }
  });
}

export async function scoreBreakdown(job: ScrapedJob, payload: { resumeText?: string }): Promise<JobScoreBreakdown> {
  const resumeText = typeof payload.resumeText === 'string' ? payload.resumeText.slice(0, MAX_RESUME_CHARS) : '';

  const index = getSearchIndex();
  const hasResume = resumeText.trim().length > 0;
  const explanation = hasResume && index ? explainIndexedResume(index.store, job, resumeText) : undefined;
  const unstretched = hasResume ? calculateResumeScore(job, resumeText) : 0;
  // The search's own scale (resumeStretch.ts): the tile's score.
  const stretch = hasResume ? rememberedStretch(resumeText) : 1;
  const resumeScore = stretchScore(unstretched, stretch);

  const postedDate = job.posted ? new Date(job.posted) : null;
  const daysAgo = postedDate && !Number.isNaN(postedDate.getTime()) ? Math.max(0, (Date.now() - postedDate.getTime()) / 86_400_000) : null;


  return {
    resume: { score: resumeScore, hasResume, ...(explanation ? { explanation } : {}), ...(stretch !== 1 ? { stretch, beforeStretch: unstretched } : {}) },
    fresh: { score: getJobFreshnessScore(job), posted: job.posted ? String(job.posted) : null, daysAgo, stale: job.is_stale === true },
  };
}
