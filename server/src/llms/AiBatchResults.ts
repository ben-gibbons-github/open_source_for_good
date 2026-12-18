import { getCacheDb } from '../database/connection.js'
import { upsertLlmAnswer } from '../database/CacheDatabase.js'
import { dropAiBatchRequest, type AiBatchTask } from './LlmBatchRequestStore.js'

// Answers from the Gemini Batch API, applied to the employer records. The notebook
// (server/notebooks/ai_batch.ipynb) records every batch job it sends (ai_batch_jobs) and each request in it
// (ai_batch_items), before creating the job, so a cancelled notebook can pick the job up again; when the job
// finishes it writes each answer (or error) to its item. The server applies new answers every minute
// through the same parsing and saving as a live call (SearchCompanyAiUnified.ts, employer classification),
// so the employer records, the search index and what's in memory stay one; only the server writes employer
// records. Keep the table definitions in step with the notebook's.

export const AI_BATCH_TABLES_SQL = `
  CREATE TABLE IF NOT EXISTS ai_batch_jobs (
    local_id TEXT PRIMARY KEY,
    job_name TEXT,
    task TEXT NOT NULL,
    model TEXT NOT NULL,
    request_count INTEGER NOT NULL,
    state TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    finished_at_ms INTEGER,
    collected INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER,
    output_tokens INTEGER
  );
  CREATE TABLE IF NOT EXISTS ai_batch_items (
    local_id TEXT NOT NULL,
    task TEXT NOT NULL,
    key TEXT NOT NULL,
    employer_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    prompt TEXT NOT NULL,
    answer TEXT,
    error TEXT,
    answered_at_ms INTEGER,
    applied_at_ms INTEGER,
    apply_error TEXT,
    PRIMARY KEY (local_id, task, key)
  );
  CREATE INDEX IF NOT EXISTS ai_batch_items_to_apply ON ai_batch_items (answered_at_ms) WHERE answer IS NOT NULL AND applied_at_ms IS NULL;
`

export interface AiBatchAnswer {
  task: AiBatchTask
  /** The batch item's id: `hand-...` for a Claude session's hand answer (python/hand_score.py), else the batch job's. */
  localId?: string
  key: string
  employerName: string
  promptVersion: string
  prompt: string
  answer: string
  /** The pipeline version that wrote it (ai_batch_items.pipeline_version, python/ai_batch.py's stamp), when the table has it. */
  pipelineVersion?: string | null
}

/** Applies one answer; returns an error message when it can't be used. */
export type AiBatchAnswerHandler = (answer: AiBatchAnswer) => string | null

const handlers = new Map<AiBatchTask, AiBatchAnswerHandler>()
const POLL_MS = Math.max(10_000, Number(process.env.AI_BATCH_POLL_MS ?? 60_000))
const APPLY_PER_PASS = 500

let tablesReady = false
let timer: NodeJS.Timeout | null = null

export function ensureAiBatchTables(): void {
  if (!tablesReady) {
    getCacheDb().exec(AI_BATCH_TABLES_SQL)
    tablesReady = true
  }
}

export function registerAiBatchAnswerHandler(task: AiBatchTask, handler: AiBatchAnswerHandler): void {
  handlers.set(task, handler)
}

/** Applies answers that have arrived since the last pass; returns how many were applied and failed. */
export function applyAiBatchAnswers(limit = APPLY_PER_PASS): { applied: number; failed: number } {
  ensureAiBatchTables()
  const db = getCacheDb()
  // The python side adds pipeline_version (ai_batch.stamp_pipeline); a fresh database may not have it yet.
  const hasVersion = (db.prepare('PRAGMA table_info(ai_batch_items)').all() as Array<{ name?: string }>).some((c) => c.name === 'pipeline_version')
  const rows = db.prepare(`
    SELECT local_id, task, key, employer_name, prompt_version, prompt, answer, ${hasVersion ? 'pipeline_version' : 'NULL AS pipeline_version'}
    FROM ai_batch_items
    WHERE answer IS NOT NULL AND applied_at_ms IS NULL
    ORDER BY answered_at_ms
    LIMIT ?
  `).all(limit) as Array<{ local_id: string; task: string; key: string; employer_name: string; prompt_version: string; prompt: string; answer: string; pipeline_version: string | null }>
  const mark = db.prepare('UPDATE ai_batch_items SET applied_at_ms = ?, apply_error = ? WHERE local_id = ? AND task = ? AND key = ?')
  let applied = 0
  let failed = 0
  for (const row of rows) {
    const task = row.task as AiBatchTask
    const handler = handlers.get(task)
    if (!handler) {
      // Its module isn't loaded in this process: leave the answer for a pass that has it.
      continue
    }
    let error: string | null
    try {
      error = handler({ task, localId: row.local_id, key: row.key, employerName: row.employer_name, promptVersion: row.prompt_version, prompt: row.prompt, answer: row.answer, pipelineVersion: row.pipeline_version })
    } catch (caught) {
      error = String(caught)
    }
    mark.run(Date.now(), error, row.local_id, row.task, row.key)
    if (error) {
      failed += 1
      continue
    }
    applied += 1
    // Paid for once: the same question asked live later reads this answer (LLMCache.ts).
    upsertLlmAnswer({ question: row.prompt.trim(), promptVersion: row.prompt_version.trim(), answer: row.answer.trim() })
    dropAiBatchRequest(task, row.key)
  }
  if (rows.length > 0) {
    console.log(`[AiBatch] Applied ${applied} batch answer(s)${failed > 0 ? `, ${failed} unusable` : ''}.`)
  }
  return { applied, failed }
}

/** Checks for new batch answers every minute (the first check a minute after startup, out of its way). */
export function startAiBatchResultPolling(): void {
  if (timer) {
    return
  }
  timer = setInterval(() => {
    try {
      // A long backlog is applied a pass at a time, without holding the server for long.
      applyAiBatchAnswers()
    } catch (error) {
      console.error('[AiBatch] Applying batch answers failed:', error)
    }
  }, POLL_MS)
  timer.unref()
}
