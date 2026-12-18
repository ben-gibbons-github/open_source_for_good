/**
 * One pass of `npm run scoring-versions -- apply` (scoringVersionsCli.ts), the server's own upkeep that must go on while the
 * dev server refuses to start on a mix of scoring versions (ScoringVersions.ts; the owner's "Strict now", 2026-10-24):
 *   1. the employer renames (data/employer-renames.txt) on the stored jobs, the same pass the server runs at start and
 *      every 5 minutes (EmployerRenames.renameStoredEmployerJobs: the jobs DB and the search index, an answer researched
 *      from a moved job dropped), so the name cleanups take effect while it is down;
 *   2. the recorded batch answers (hand re-records included) applied to the employer records;
 *   3. the stored scorecards re-scored and their versions stamped;
 *   4. (2026-11-05, the owner) the employers whose rubric grade is new or changed moved to their new score level in the search
 *      index (RubricSync.ts): the rubric grades are the scores now.
 * The steps are passed in by a test (a temp database); by default they are the server's own.
 */
import { getCacheDb } from '../../database/connection.js'
import { applyBusyTimeout } from '../../database/lockRetry.js'
export interface ApplyPassSteps {
  renameStoredEmployerJobs: () => Promise<number>
  applyAiBatchAnswers: () => { applied: number; failed: number }
  rescoreStoredScorecards: () => Promise<number>
  stampAnswerVersions: () => unknown
  /** Optional: the rubric step; the server's own when not given. */
  syncRubricGrades?: () => Promise<number>
}

export interface ApplyPassResult { renamed: number; applied: number; failed: number; rescored: number; rubricSynced?: number }

async function serverSteps(): Promise<ApplyPassSteps> {
  const { renameStoredEmployerJobs } = await import('../../scraping/core/EmployerRenames.js')
  const { applyAiBatchAnswers } = await import('../../llms/AiBatchResults.js')
  // Its import registers the company-ai answer handler (as the server's does).
  const { rescoreStoredScorecards } = await import('../SearchCompanyAiUnified.js')
  const { stampAnswerVersions } = await import('./ScoringVersions.js')
  const { syncRubricGrades } = await import('./RubricSync.js')
  return { renameStoredEmployerJobs, applyAiBatchAnswers: () => applyAiBatchAnswers(), rescoreStoredScorecards, stampAnswerVersions: () => stampAnswerVersions(), syncRubricGrades }
}

export async function applyPass(steps?: Partial<ApplyPassSteps>): Promise<ApplyPassResult> {
  // 2026-10-27 (item 10): this pass's connection waits 60 s for a lock held by another writer (lockRetry.ts).
  applyBusyTimeout((sql) => getCacheDb().exec(sql))
  const required = ['renameStoredEmployerJobs', 'applyAiBatchAnswers', 'rescoreStoredScorecards', 'stampAnswerVersions']
  const all = { ...(steps && required.every((k) => k in steps) ? {} : await serverSteps()), ...steps } as ApplyPassSteps
  // 2026-12-15 (the owner's goal: optimize the throughput of step 11; this pass is the longest serial step of a batch cycle, 15 to 30 minutes): the seconds each stage takes are logged, so the slow one can be fixed.
  let stageStart = Date.now()
  const stage = (name: string): void => { console.log(`[ApplyPass] ${name}: ${((Date.now() - stageStart) / 1000).toFixed(1)} s`); stageStart = Date.now() }
  const renamed = await all.renameStoredEmployerJobs()
  stage('renameStoredEmployerJobs')
  let applied = 0
  let failed = 0
  for (;;) {
    const pass = all.applyAiBatchAnswers()
    applied += pass.applied
    failed += pass.failed
    if (pass.applied + pass.failed === 0) break
  }
  stage('applyAiBatchAnswers')
  const rescored = await all.rescoreStoredScorecards()
  stage('rescoreStoredScorecards')
  all.stampAnswerVersions()
  stage('stampAnswerVersions')
  const rubricSynced = all.syncRubricGrades ? await all.syncRubricGrades() : undefined
  stage('syncRubricGrades')
  return { renamed, applied, failed, rescored, ...(rubricSynced === undefined ? {} : { rubricSynced }) }
}
