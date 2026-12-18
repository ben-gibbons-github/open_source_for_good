import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { isGeminiCreditsExhausted } from '../llms/AskLLM.js';
import { isUnnamedEmployer } from '../scraping/core/UnnamedEmployer.js';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import scrapedEmployerCache from '../scraping/core/ScrapedEmployerCache.js';
import { employerHasSummary } from '../scraping/core/EmployerNameAlias.js';
import {
  buildUnifiedCompanyAiPrompt,
  getCurrentCompanyAiScores,
  runUnifiedCompanyAiAsync,
  UNIFIED_COMPANY_AI_PROMPT_VERSION,
} from '../searching/SearchCompanyAiUnified.js';
import {
  getLlmBatchRequestsFilePath,
  isLlmBatchAsyncEnabled,
  replaceAiBatchRequests,
  getAiBatchQueueLimit,
  type AiBatchRequest,
} from '../llms/LlmBatchRequestStore.js';
import { clearActiveOperation, setActiveOperation } from '../server/ServerActivityTracker.js';
import { isEmployerAiBackedOff } from '../searching/EmployerAiFailureBackoff.js';
import { logBackgroundTaskEnd, logBackgroundTaskStart } from './BackgroundTaskTiming.js';
import { meetsMinimumPromptVersion } from '../scraping/core/PromptVersionGate.js';

const BACKGROUND_AI_CONCURRENCY = Math.max(
  1,
  Number(process.env.BACKGROUND_AI_CONCURRENCY ?? 2),
);
const BACKGROUND_AI_HEARTBEAT_MS = Math.max(
  5_000,
  Number(process.env.BACKGROUND_AI_HEARTBEAT_MS ?? 30_000),
);

// employerHasSummary also answers for score-only records (SEARCH_BACKEND=index builds the queue from them). Answers from
// a prompt older than COMPANY_AI_MIN_PROMPT_VERSION count as missing, so those employers are asked again (PromptVersionGate.ts).
function employerHasAuditData(employer: ScrapedEmployer): boolean {
  return meetsMinimumPromptVersion(employer) && (
    employer.ai_score > 0 ||
    employer.ai_red_flag_score > 0 ||
    employerHasSummary(employer, 'ai_summary') ||
    employerHasSummary(employer, 'ai_red_flag_summary')
  );
}

function employerHasImpactData(employer: ScrapedEmployer): boolean {
  return meetsMinimumPromptVersion(employer) && (
    employer.ai_impact_score > 0 ||
    employerHasSummary(employer, 'ai_impact_summary')
  );
}

function employerHasQualityOfLifeData(employer: ScrapedEmployer): boolean {
  return meetsMinimumPromptVersion(employer) && (
    employer.employeeQualityOfLifeScore > 0 ||
    employerHasSummary(employer, 'employeeQualityOfLifeSummary')
  );
}

function employerHasAnyAiData(employer: ScrapedEmployer): boolean {
  return employerHasAuditData(employer)
    || employerHasImpactData(employer)
    || employerHasQualityOfLifeData(employer);
}

function getEmployerAiRecords(job: ScrapedJob): ScrapedEmployer[] {
  // Pool jobs get their (alias-aware) employer attached at load, and AI results update
  // that same object, so it's the record to judge. Consulting the exact-name cache
  // too made a stale legacy record for one spelling force a paid refresh of a company
  // already refreshed under another spelling.
  if (job.scrapedEmployer) {
    return [job.scrapedEmployer];
  }

  const cachedEmployer = scrapedEmployerCache.getCachedEmployerByName(String(job.company_name ?? '').trim());
  return cachedEmployer ? [cachedEmployer] : [];
}

function hasAnyAiData(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(employerHasAnyAiData);
}

function hasAuditData(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(employerHasAuditData);
}

function hasImpactData(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(employerHasImpactData);
}

function hasQualityOfLifeData(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(employerHasQualityOfLifeData);
}

function hasCompleteAiData(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(
    (employer) => employerHasAuditData(employer)
      && employerHasImpactData(employer)
      && employerHasQualityOfLifeData(employer),
  );
}

function normalizePromptVersion(value: unknown): string {
  return String(value ?? '').trim() || '1.0';
}

const AI_RECALCULATION_PROMPT_VERSIONS = new Set(['3.0', '4.0']);

function hasLegacyPromptImpactOverThreshold(employer: ScrapedEmployer): boolean {
  return AI_RECALCULATION_PROMPT_VERSIONS.has(normalizePromptVersion(employer.promptVersion))
    && Number.isFinite(Number(employer.ai_impact_score))
    && Number(employer.ai_impact_score) > 60;
}

function needsLegacyPromptRefresh(job: ScrapedJob): boolean {
  return getEmployerAiRecords(job).some(hasLegacyPromptImpactOverThreshold);
}

// COMPANY_AI_REFRESH_VERSIONS (e.g. "7.0"): employers whose AI answers come from these prompt versions are asked again
// with the current one. Opt-in, since each costs a paid call (about $0.008 an employer for prompt 8.0 in batch).
const REFRESH_PROMPT_VERSIONS = new Set(
  String(process.env.COMPANY_AI_REFRESH_VERSIONS ?? '').split(',').map((version) => version.trim()).filter(Boolean),
);

function needsPromptVersionRefresh(job: ScrapedJob): boolean {
  if (REFRESH_PROMPT_VERSIONS.size === 0) {
    return false;
  }
  return getEmployerAiRecords(job).some((employer) => {
    const version = normalizePromptVersion(employer.promptVersion);
    return REFRESH_PROMPT_VERSIONS.has(version) && version !== UNIFIED_COMPANY_AI_PROMPT_VERSION;
  });
}

function needsAiEnrichment(job: ScrapedJob): boolean {
  // No company to research behind "Employer not named" and other placeholders.
  if (isUnnamedEmployer(getEmployerName(job))) {
    return false;
  }

  if (needsLegacyPromptRefresh(job) || needsPromptVersionRefresh(job)) {
    return true;
  }

  return !hasCompleteAiData(job);
}

function getEmployerName(job: ScrapedJob): string {
  const fromCompanyName = String(job.company_name ?? '').trim();
  if (fromCompanyName.length > 0) {
    return fromCompanyName;
  }

  const fromScrapedEmployer = String(job.scrapedEmployer?.name ?? '').trim();
  if (fromScrapedEmployer.length > 0) {
    return fromScrapedEmployer;
  }

  return 'Unknown Employer';
}

function normalizeEmployerKey(name: string): string {
  return name.trim().toLowerCase();
}

/** Same key runUnifiedCompanyAiAsync records failures under. */
function getEmployerKeyForBackoff(job: ScrapedJob): string {
  return normalizeEmployerKey(String(job.scrapedEmployer?.name || job.company_name || ''));
}

function isSoftwareTitle(job: ScrapedJob): boolean {
  const title = String(job.name ?? '').trim().toLowerCase();
  return title.includes('software');
}

function summarizePromptVersions(job: ScrapedJob): string {
  const versions = new Set(
    getEmployerAiRecords(job)
      .map((employer) => normalizePromptVersion(employer.promptVersion))
      .filter((value) => value.length > 0),
  );
  return versions.size > 0 ? Array.from(versions).join(',') : 'none';
}

/** One employer in the AI queue: its representative job is loaded only when its turn comes. */
interface AiQueueBucket {
  employerName: string;
  jobCount: number;
  title: string;
  loadJob(): ScrapedJob | null;
}

interface AiQueueRunOptions {
  startedAtMs: number;
  workerTimingStart: number;
  /** Re-check the employer's AI data right before calling (the queue may be minutes old). */
  recheckBeforeCall: boolean;
}

// One queue runs at a time; a newer queue (SEARCH_BACKEND=index rebuilds it after each scrape run)
// replaces the pending part of the running one.
let activeQueue: { buckets: AiQueueBucket[]; next: number } | null = null;

const CREDITS_EXHAUSTED_MESSAGE = '[BackgroundAI] Stopped: Gemini prepayment credits are depleted; no more AI requests this server run.';

export function startBackgroundAiEnrichmentJobs(jobs: ScrapedJob[]): void {
  if (isGeminiCreditsExhausted()) {
    console.warn(CREDITS_EXHAUSTED_MESSAGE);
    return;
  }
  const startedAtMs = Date.now();
  const workerTimingStart = logBackgroundTaskStart('BackgroundAI:worker', {
    totalJobs: jobs.length,
  });
  const employerQueueConcurrency = 1;

  const forcedLegacyRefreshJobs = jobs.filter(needsLegacyPromptRefresh);
  const needingAi = jobs.filter(needsAiEnrichment);
  // Employers whose recent answers were unusable are skipped until their backoff ends.
  const candidates = needingAi.filter((job) => !isEmployerAiBackedOff(getEmployerKeyForBackoff(job)));
  const backedOffJobs = needingAi.length - candidates.length;
  const skippedCompletedJobs = jobs.length - needingAi.length;
  if (candidates.length === 0) {
    console.log(
      `[BackgroundAI] Skipping: all ${jobs.length} jobs belong to companies with existing audit/impact/quality-of-life data (${backedOffJobs} to companies whose recent AI answers were unusable).`,
    );
    return;
  }

  console.log(
    `[BackgroundAI] Triggered for ${jobs.length} jobs. Enrichment needed for ${candidates.length} jobs (forced legacy prompt refresh=${forcedLegacyRefreshJobs.length}); skipped ${skippedCompletedJobs} jobs whose companies already have AI stats and ${backedOffJobs} whose companies' recent answers were unusable. Concurrency=${employerQueueConcurrency}.`,
  );

  const employerBuckets = new Map<string, { employerName: string; jobs: ScrapedJob[] }>();
  for (const job of candidates) {
    const employerName = getEmployerName(job);
    const key = normalizeEmployerKey(employerName);
    const existing = employerBuckets.get(key);
    if (existing) {
      existing.jobs.push(job);
      continue;
    }

    employerBuckets.set(key, { employerName, jobs: [job] });
  }

  const sortedEmployerBuckets = Array.from(employerBuckets.values()).sort(
    (a, b) => b.jobs.length - a.jobs.length,
  );

  if (!isLlmBatchAsyncEnabled()) {
    const missingAuditCount = candidates.filter((job) => !hasAuditData(job)).length;
    const missingImpactCount = candidates.filter((job) => !hasImpactData(job)).length;
    const missingQualityOfLifeCount = candidates.filter((job) => !hasQualityOfLifeData(job)).length;
    const forcedLegacyRefreshCount = candidates.filter(needsLegacyPromptRefresh).length;
    console.log(
      `[BackgroundAI] Candidates summary: uniqueEmployers=${sortedEmployerBuckets.length}, missingAudit=${missingAuditCount}, missingImpact=${missingImpactCount}, missingQualityOfLife=${missingQualityOfLifeCount}, forcedLegacyPromptRefresh=${forcedLegacyRefreshCount}.`,
    );
  }

  runAiQueue(
    sortedEmployerBuckets.map((bucket) => ({
      employerName: bucket.employerName,
      jobCount: bucket.jobs.length,
      title: String(bucket.jobs[0].name ?? ''),
      loadJob: () => bucket.jobs[0],
    })),
    { startedAtMs, workerTimingStart, recheckBeforeCall: false },
  );
}

/** A company in SEARCH_BACKEND=index's AI queue (built from the search index, not a job list). */
export interface EmployerAiEntry {
  employerName: string;
  /** Its current (non-stale) jobs. */
  jobCount: number;
  /** Title of the representative job (for the software-roles heartbeat counter). */
  title: string;
  /** The employer record the company's jobs use (alias-aware). */
  employer: ScrapedEmployer;
  /** Loads the representative job in full, with its employer attached. */
  loadJob(): ScrapedJob | null;
}

/** Queues AI for companies from the search index; same rules and order as startBackgroundAiEnrichmentJobs. */
export function startBackgroundAiEnrichmentForEmployers(entries: EmployerAiEntry[]): void {
  if (isGeminiCreditsExhausted()) {
    console.warn(CREDITS_EXHAUSTED_MESSAGE);
    return;
  }
  const startedAtMs = Date.now();
  const workerTimingStart = logBackgroundTaskStart('BackgroundAI:worker', { totalEmployers: entries.length });
  const asJob = (entry: EmployerAiEntry): ScrapedJob => ({ company_name: entry.employerName, scrapedEmployer: entry.employer } as ScrapedJob);
  const totalJobs = entries.reduce((sum, entry) => sum + entry.jobCount, 0);
  const needingAi = entries.filter((entry) => needsAiEnrichment(asJob(entry)));
  const candidates = needingAi.filter((entry) => !isEmployerAiBackedOff(getEmployerKeyForBackoff(asJob(entry))));
  const jobsOf = (list: EmployerAiEntry[]) => list.reduce((sum, entry) => sum + entry.jobCount, 0);
  if (candidates.length === 0) {
    console.log(
      `[BackgroundAI] Skipping: all ${entries.length} companies (${totalJobs} current jobs) have audit/impact/quality-of-life data (${needingAi.length} whose recent AI answers were unusable).`,
    );
    return;
  }

  const forcedLegacyRefresh = candidates.filter((entry) => needsLegacyPromptRefresh(asJob(entry)));
  console.log(
    `[BackgroundAI] Triggered for ${entries.length} companies with ${totalJobs} current jobs. Enrichment needed for ${candidates.length} companies / ${jobsOf(candidates)} jobs (forced legacy prompt refresh=${forcedLegacyRefresh.length}); skipped ${entries.length - needingAi.length} companies that already have AI stats and ${needingAi.length - candidates.length} whose recent answers were unusable.`,
  );
  if (!isLlmBatchAsyncEnabled()) {
    console.log(
      `[BackgroundAI] Candidates summary: uniqueEmployers=${candidates.length}, ` +
      `missingAudit=${jobsOf(candidates.filter((entry) => !hasAuditData(asJob(entry))))}, ` +
      `missingImpact=${jobsOf(candidates.filter((entry) => !hasImpactData(asJob(entry))))}, ` +
      `missingQualityOfLife=${jobsOf(candidates.filter((entry) => !hasQualityOfLifeData(asJob(entry))))}, ` +
      `forcedLegacyPromptRefresh=${jobsOf(forcedLegacyRefresh)}.`,
    );
  }

  runAiQueue(
    [...candidates].sort((a, b) => b.jobCount - a.jobCount).map((entry) => ({
      employerName: entry.employerName,
      jobCount: entry.jobCount,
      title: entry.title,
      loadJob: entry.loadJob,
    })),
    { startedAtMs, workerTimingStart, recheckBeforeCall: true },
  );
}

function runAiQueue(buckets: AiQueueBucket[], options: AiQueueRunOptions): void {
  const { startedAtMs, workerTimingStart, recheckBeforeCall } = options;
  const totalEmployers = buckets.length;

  if (isLlmBatchAsyncEnabled()) {
    void (async () => {
      const batchExportStart = logBackgroundTaskStart('BackgroundAI:batchExport', {
        representativeJobs: buckets.length,
      });
      const requests: AiBatchRequest[] = [];
      const limit = getAiBatchQueueLimit();
      for (let index = 0; index < buckets.length && requests.length < limit; index += 1) {
        const job = buckets[index].loadJob();
        if (job) {
          requests.push({
            task: 'company-ai',
            key: getEmployerKeyForBackoff(job),
            employerName: String(job.scrapedEmployer?.name ?? job.company_name ?? buckets[index].employerName),
            promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION,
            prompt: buildUnifiedCompanyAiPrompt(job),
          });
        }
        if (index % 500 === 499) await new Promise<void>((resolve) => setImmediate(resolve));
      }

      replaceAiBatchRequests('company-ai', requests);
      logBackgroundTaskEnd('BackgroundAI:batchExport', batchExportStart, {
        requestCount: requests.length,
      });
      const durationMs = Date.now() - startedAtMs;
      console.log(
        `[BackgroundAI] Batch mode: queued ${requests.length} of ${totalEmployers} company AI request(s) (one per employer, most open roles first, at most ${limit}) in ${getLlmBatchRequestsFilePath()} for the batch notebook (${durationMs}ms).`,
      );
      logBackgroundTaskEnd('BackgroundAI:worker', workerTimingStart, {
        mode: 'batch',
        requestCount: requests.length,
      });
    })().catch((error) => {
      console.error('[BackgroundAI] Failed to export pending batch LLM requests:', error);
      logBackgroundTaskEnd('BackgroundAI:worker', workerTimingStart, {
        mode: 'batch',
        error: error instanceof Error ? error.message : String(error),
      });
    });

    return;
  }

  const softwareRepresentativeCount = buckets.filter((bucket) => bucket.title.toLowerCase().includes('software')).length;
  console.log(
    `[BackgroundAI] Employer queue built: ${totalEmployers} employer bucket(s), sorted by open-role count descending. Running AI for first job in each employer bucket.`,
  );
  console.log(
    `[BackgroundAI] Heartbeat target filter: title contains "software" (${softwareRepresentativeCount}/${buckets.length} representative jobs).`,
  );

  if (activeQueue) {
    activeQueue.buckets = buckets;
    activeQueue.next = 0;
    console.log(`[BackgroundAI] Replaced the running queue's pending employers with this one (${totalEmployers}).`);
    return;
  }
  const queue = { buckets, next: 0 };
  activeQueue = queue;

  void (async () => {
    let processedEmployers = 0;
    let processedSoftwareEmployers = 0;
    let skippedEmployers = 0;
    let auditCompleted = 0;
    let impactCompleted = 0;
    let qualityOfLifeCompleted = 0;

    let auditFailed = 0;
    let impactFailed = 0;
    let qualityOfLifeFailed = 0;

    const heartbeatTimer = setInterval(() => {
      const heartbeatOp = 'heartbeat:background-ai'
      const heartbeatStart = logBackgroundTaskStart('BackgroundAI:heartbeatTick');
      setActiveOperation(heartbeatOp)
      try {
        const elapsedMs = Date.now() - startedAtMs;
        const elapsedSeconds = (elapsedMs / 1000).toFixed(1);
        const queued = queue.buckets.length;
        const percent =
          queued > 0
            ? ((queue.next / queued) * 100).toFixed(1)
            : '100.0';
        console.log(
          `[BackgroundAI] Heartbeat: processedEmployers=${processedEmployers} (queue ${queue.next}/${queued}, ${percent}%), softwareRepresentativeProcessed=${processedSoftwareEmployers}, elapsed=${elapsedSeconds}s, audit ok/fail=${auditCompleted}/${auditFailed}, impact ok/fail=${impactCompleted}/${impactFailed}, qol ok/fail=${qualityOfLifeCompleted}/${qualityOfLifeFailed}.`,
        );
      } finally {
        clearActiveOperation(heartbeatOp)
        logBackgroundTaskEnd('BackgroundAI:heartbeatTick', heartbeatStart, {
          processedEmployers,
          totalEmployers: queue.buckets.length,
        });
      }
    }, BACKGROUND_AI_HEARTBEAT_MS);

    try {
      while (queue.next < queue.buckets.length) {
        if (isGeminiCreditsExhausted()) {
          console.warn(`${CREDITS_EXHAUSTED_MESSAGE} ${queue.buckets.length - queue.next} employer(s) left unqueued.`);
          queue.buckets = [];
          queue.next = 0;
          break;
        }
        const index = queue.next;
        const bucket = queue.buckets[index];
        queue.next += 1;
        const queueLength = queue.buckets.length;
        const employerTaskStart = logBackgroundTaskStart('BackgroundAI:employerTask', {
          index: index + 1,
          totalEmployers: queueLength,
        });
        const job = bucket.loadJob();
        const employerName = bucket.employerName;
        const employerJobCount = bucket.jobCount;
        if (!job) {
          console.warn(`[BackgroundAI] Employer skipped ${index + 1}/${queueLength}: ${employerName} (its representative job is no longer stored)`);
          skippedEmployers += 1;
          logBackgroundTaskEnd('BackgroundAI:employerTask', employerTaskStart, { employerName, skipped: 'missing job' });
          continue;
        }
        if (recheckBeforeCall && (!needsAiEnrichment(job) || isEmployerAiBackedOff(getEmployerKeyForBackoff(job)))) {
          skippedEmployers += 1;
          logBackgroundTaskEnd('BackgroundAI:employerTask', employerTaskStart, { employerName, skipped: 'already has AI data' });
          continue;
        }
        const jobTitle = String(job.name ?? '').trim() || 'Unknown Job';
        const shouldForceLegacyRefresh = needsLegacyPromptRefresh(job);
        const preHasAudit = hasAuditData(job);
        const preHasImpact = hasImpactData(job);
        const preHasQuality = hasQualityOfLifeData(job);
        const promptVersions = summarizePromptVersions(job);
        console.log(
          `[BackgroundAI] Employer start ${index + 1}/${queueLength}: ${employerName} | representative job: ${jobTitle} (roles=${employerJobCount}, forcedLegacyPromptRefresh=${shouldForceLegacyRefresh})`,
        );
        console.log(
          `[BackgroundAI] Employer precheck ${index + 1}/${queueLength}: ${employerName} | hasAudit=${preHasAudit}, hasImpact=${preHasImpact}, hasQualityOfLife=${preHasQuality}, promptVersions=${promptVersions}`,
        );

        const unifiedResult = await runUnifiedCompanyAiAsync(job, true, shouldForceLegacyRefresh);
        const currentScores = getCurrentCompanyAiScores(job);

        if (!unifiedResult.error && currentScores.auditScore > 0) {
          auditCompleted += 1;
        } else {
          auditFailed += 1;
        }

        if (!unifiedResult.error && currentScores.impactScore > 0) {
          impactCompleted += 1;
        } else {
          impactFailed += 1;
        }

        if (!unifiedResult.error && currentScores.qualityOfLifeScore > 0) {
          qualityOfLifeCompleted += 1;
        } else {
          qualityOfLifeFailed += 1;
        }

        processedEmployers += 1;
        if (isSoftwareTitle(job)) {
          processedSoftwareEmployers += 1;
        }

        const employersLeft = Math.max(0, queue.buckets.length - queue.next);

        const auditState = !unifiedResult.error && currentScores.auditScore > 0
          ? 'ok'
          : `failed: ${unifiedResult.error ?? 'no audit data returned'}`;
        const impactState = !unifiedResult.error && currentScores.impactScore > 0
          ? 'ok'
          : `failed: ${unifiedResult.error ?? 'no impact data returned'}`;
        const qualityState = !unifiedResult.error && currentScores.qualityOfLifeScore > 0
          ? 'ok'
          : `failed: ${unifiedResult.error ?? 'no quality-of-life data returned'}`;
        if (impactState.startsWith('failed:') || qualityState.startsWith('failed:') || auditState.startsWith('failed:')) {
          console.error(
            `[BackgroundAI] Employer failure details ${processedEmployers}/${queueLength}: ${employerName} | source=${String(job.source ?? '').trim()} | url=${String(job.source_url ?? '').trim()} | title=${jobTitle}`,
          );
        }
        console.log(
          `[BackgroundAI] Employer done ${processedEmployers}/${queueLength}: ${employerName} (roles=${employerJobCount}, employersLeft=${employersLeft}) | ${jobTitle} (audit=${auditState}, impact=${impactState}, qol=${qualityState})`,
        );

        if (processedEmployers % 100 === 0) {
          console.log(
            `[BackgroundAI] Progress ${processedEmployers} employers (audit ok=${auditCompleted}, impact ok=${impactCompleted}, qol ok=${qualityOfLifeCompleted})`,
          );
        }
        logBackgroundTaskEnd('BackgroundAI:employerTask', employerTaskStart, {
          employerName,
          employerJobCount,
          auditFailed,
          impactFailed,
          qualityOfLifeFailed,
        });
      }

      clearInterval(heartbeatTimer);

      const durationMs = Date.now() - startedAtMs;
      console.log(
        `[BackgroundAI] Complete in ${durationMs}ms. ` +
          `audit ok=${auditCompleted}, failed=${auditFailed}; ` +
          `impact ok=${impactCompleted}, failed=${impactFailed}; ` +
          `qualityOfLife ok=${qualityOfLifeCompleted}, failed=${qualityOfLifeFailed}; skipped=${skippedEmployers}.`,
      );
      logBackgroundTaskEnd('BackgroundAI:worker', workerTimingStart, {
        mode: 'inline',
        processedEmployers,
        totalEmployers: queue.buckets.length,
      });
    } catch (error) {
      clearInterval(heartbeatTimer);
      const durationMs = Date.now() - startedAtMs;
      const message = error instanceof Error ? error.message : String(error);
      console.error(`[BackgroundAI] Worker failed after ${durationMs}ms: ${message}`);
      logBackgroundTaskEnd('BackgroundAI:worker', workerTimingStart, {
        mode: 'inline',
        error: message,
      });
    } finally {
      if (activeQueue === queue) activeQueue = null;
    }
  })();
}
