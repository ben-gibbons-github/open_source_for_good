import type { Socket } from 'socket.io';

import { callbackRateLimitError, consumeLeakyBucket, emitRateLimitError } from './rateLimit/RateLimit.js';
import { selectCompanyJobs, selectSeedJob } from './rerollai/jobSelection.js';
import { hydrateJobs } from '../searchIndex/indexedJobs.js';
import { findIndexedJobByTitle, findIndexedJobByUrl, indexedCompanyJobs, isIndexServing } from '../searchIndex/indexServer.js';
import { runRerollForCompany } from './rerollai/runReroll.js';
import type { RegisterRerollAiDebugOptions, RerollCallback, RerollPayload } from './rerollai/types.js';

export function registerRerollAiDebugHandler(
  socket: Socket,
  options: RegisterRerollAiDebugOptions,
): void {
  const { searchDebugEnabled, getJobs } = options;

  socket.on(
    'job:reroll-ai',
    (
      payload: RerollPayload,
      callback?: RerollCallback,
    ) => {
      if (!searchDebugEnabled) {
        callbackRateLimitError(callback, {
          auditScore: 0,
          auditText: '',
          error: 'Debug AI re-roll is disabled on this server',
        });
        return;
      }

      if (!consumeLeakyBucket(socket.id, 'job:audit')) {
        emitRateLimitError(socket, 'job:audit');
        callbackRateLimitError(callback, {
          auditScore: 0,
          auditText: '',
          error: 'Rate limit exceeded for debug AI re-roll',
        });
        return;
      }

      // SEARCH_BACKEND=index: look the job and a sample of its company's jobs up in the index.
      const indexServing = isIndexServing();
      const jobs = indexServing ? [] : getJobs();
      const indexedSeed = !indexServing ? undefined : payload.source_url
        ? findIndexedJobByUrl(payload.source_url)
        : findIndexedJobByTitle(String(payload.name ?? ''), String(payload.company_name ?? ''));
      const seedJob = indexServing ? (indexedSeed ? hydrateJobs([indexedSeed])[0] : undefined) : selectSeedJob(jobs, payload);

      if (!seedJob) {
        callback?.({ auditScore: 0, auditText: '', error: 'Job not found' });
        return;
      }

      const { companyJobs, representativeJob } = indexServing
        ? (() => {
          const sample = hydrateJobs(indexedCompanyJobs(String(seedJob.scrapedEmployer?.name || seedJob.company_name || ''), 50));
          return { companyJobs: sample, representativeJob: sample[0] ?? seedJob };
        })()
        : selectCompanyJobs(jobs, seedJob);

      void (async () => {
        try {
          await runRerollForCompany(socket, seedJob, companyJobs, representativeJob, callback);
        } catch (error) {
          const message = error instanceof Error ? error.message : String(error);
          callback?.({
            auditScore: 0,
            auditText: '',
            error: `Debug AI re-roll failed: ${message}`,
          });
          console.error(`[SearchDebug] AI re-roll failed for ${String(seedJob.company_name ?? '?')}: ${message}`);
        }
      })();
    },
  );
}
