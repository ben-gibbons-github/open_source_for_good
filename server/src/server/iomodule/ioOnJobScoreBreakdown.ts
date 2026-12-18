import type { Socket } from 'socket.io';

import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import { geocodeUserLocation } from '../../searching/searchDistance/geocode.js';
import { getLocationScoreDebugInfo } from '../../searching/SearchDistance.js';
import { getJobFreshnessScore } from '../../searching/SearchFreshness.js';
import { calculateResumeScore } from '../../searching/SearchResumeMatch.js';
import { jobSalaryScore, isSalaryScoringEnabled } from '../../salary/SalaryScore.js';
import { findIndexedJobByUrl, isIndexServing } from '../../searchIndex/indexServer.js';
import { getSearchIndex } from '../../searchIndex/searchIndexRuntime.js';
import { explainIndexedResume, type ResumeScoreExplanation } from '../../searchIndex/indexedResumeScore.js';
import { rememberedStretch, stretchScore } from '../../searching/searchMain/resumeStretch.js';
import { isRedFlagHidden } from '../../searching/scorecard/RedFlagHiding.js';
import { callbackRateLimitError, consumeLeakyBucket, emitRateLimitError } from '../rateLimit/RateLimit.js';
import { MAX_LOCATION_CHARS, MAX_RESUME_CHARS } from '../../searching/searchMain/helpers.js';

/**
 * How one job's Resume, Location, Fresh and Salary scores were worked out, for the job tray (2026-10-17, the owner: "make
 * total, resume, location, fresh, and salary clickable. If you click any of them, it opens a tray below the scores that
 * show how that score was calculated with breakdowns"). Asked for when a score is clicked, so searches carry nothing more;
 * the same functions the ranking calls, on the visitor's résumé and location. The total's parts come with the search
 * (RankedJobWrapper.totalParts).
 */
export interface JobScoreBreakdown {
  /** stretch: the factor the last search with this résumé lifted its scores by (searchMain/resumeStretch.ts); 1 when none. */
  resume: { score: number; hasResume: boolean; explanation?: ResumeScoreExplanation; stretch?: number; beforeStretch?: number };
  location: {
    score: number;
    hasLocation: boolean;
    jobLocation: string;
    remote: string;
    matchedLocation: string | null;
    distanceKm: number | null;
    userCountry: string | null;
    jobCountry: string | null;
    calculation: string;
  };
  fresh: { score: number; posted: string | null; daysAgo: number | null; stale: boolean };
  salary: { enabled: boolean; score: number | null; annualUsd: number | null; estimated: boolean; posted: { min?: number; max?: number; currency?: string; period?: string } | null };
}

export function registerJobScoreBreakdownSocketOn({ socket, getJobs }: { socket: Socket; getJobs: () => ScrapedJob[] }): void {
  socket.on('job:scoreBreakdown', async (
    payload: { sourceUrl?: string; resumeText?: string; locationText?: string },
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

export async function scoreBreakdown(job: ScrapedJob, payload: { resumeText?: string; locationText?: string }): Promise<JobScoreBreakdown> {
  const resumeText = typeof payload.resumeText === 'string' ? payload.resumeText.slice(0, MAX_RESUME_CHARS) : '';
  const locationText = typeof payload.locationText === 'string' ? payload.locationText.slice(0, MAX_LOCATION_CHARS) : '';
  const user = locationText.trim().length > 0 ? await geocodeUserLocation(locationText) : null;

  const index = getSearchIndex();
  const hasResume = resumeText.trim().length > 0;
  const explanation = hasResume && index ? explainIndexedResume(index.store, job, resumeText) : undefined;
  const unstretched = hasResume ? calculateResumeScore(job, resumeText) : 0;
  // The search's own scale (resumeStretch.ts): the tile's score.
  const stretch = hasResume ? rememberedStretch(resumeText) : 1;
  const resumeScore = stretchScore(unstretched, stretch);

  const location = getLocationScoreDebugInfo(user?.lat ?? null, user?.lon ?? null, job, locationText);

  const postedDate = job.posted ? new Date(job.posted) : null;
  const daysAgo = postedDate && !Number.isNaN(postedDate.getTime()) ? Math.max(0, (Date.now() - postedDate.getTime()) / 86_400_000) : null;

  const salaryEnabled = isSalaryScoringEnabled();
  // One job: its estimate is worked out however long it takes (a search's budget left it "unknown", 2026-10-17).
  const salary = salaryEnabled ? jobSalaryScore(job) : null;
  const hasPosted = Number(job.salary_min) > 0 || Number(job.salary_max) > 0;

  return {
    resume: { score: resumeScore, hasResume, ...(explanation ? { explanation } : {}), ...(stretch !== 1 ? { stretch, beforeStretch: unstretched } : {}) },
    location: {
      score: location.locationScore,
      hasLocation: locationText.trim().length > 0,
      jobLocation: String(job.location ?? ''),
      remote: String(job.remote ?? ''),
      matchedLocation: location.matchedLocation,
      distanceKm: location.distanceKm,
      userCountry: location.userCountry,
      jobCountry: location.jobCountry,
      calculation: location.calculation,
    },
    fresh: { score: getJobFreshnessScore(job), posted: job.posted ? String(job.posted) : null, daysAgo, stale: job.is_stale === true },
    salary: {
      enabled: salaryEnabled,
      score: salary?.score ?? null,
      annualUsd: salary?.annualUsd ?? null,
      estimated: salary?.estimated ?? false,
      posted: hasPosted
        ? {
          ...(Number(job.salary_min) > 0 ? { min: Number(job.salary_min) } : {}),
          ...(Number(job.salary_max) > 0 ? { max: Number(job.salary_max) } : {}),
          ...(job.salary_currency ? { currency: String(job.salary_currency) } : {}),
          ...(job.salary_period ? { period: String(job.salary_period) } : {}),
        }
        : null,
    },
  };
}
