import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js'
import { getCacheDb } from '../database/connection.js'
import { askGeminiNoSearch, DEFAULT_GEMINI_MODEL, isGeminiCreditsExhausted } from '../llms/AskLLM.js'
import { getAiBatchQueueLimit, isLlmBatchAsyncEnabled, registerAiBatchTask, replaceAiBatchRequests } from '../llms/LlmBatchRequestStore.js'
import { registerAiBatchAnswerHandler, type AiBatchAnswer } from '../llms/AiBatchResults.js'
import { EMPLOYER_IMPACT_CATEGORY_LABELS } from '../searching/EmployerImpactCategory.js'
import { isEmployerEligibleForImpactBadge } from './EmployerBadgeEligibility.js'

const CLASSIFICATION_ENVIRONMENT = process.env.NODE_ENV === 'production' ? 'PRODUCTION' : 'DEV'

function getClassificationEnvValue(name: string): string | undefined {
  return process.env[`EMPLOYER_CLASSIFICATION_${CLASSIFICATION_ENVIRONMENT}_${name}`]
    ?? process.env[`EMPLOYER_CLASSIFICATION_${name}`]
}

function isClassificationEnvEnabled(name: string): boolean {
  const value = getClassificationEnvValue(name)
  return value === '1' || value === 'true'
}

const EMPLOYER_CLASSIFICATION_ENABLED = isClassificationEnvEnabled('ENABLED')
const CLASSIFICATION_PROMPT_VERSION = '3.0'
const DEFAULT_MAX_EMPLOYERS = 0
const DEFAULT_REQUEST_DELAY_MS = 1000
const DEFAULT_REQUEST_TIMEOUT_MS = 30_000
const DEFAULT_MAX_REQUEST_ATTEMPTS = 3
const DEFAULT_RETRY_DELAY_MS = 2_000

const CATEGORY_OPTIONS = Object.values(EMPLOYER_IMPACT_CATEGORY_LABELS)

type ClassificationCategory = (typeof CATEGORY_OPTIONS)[number]

interface EmployerClassification {
  primary_category: ClassificationCategory
  secondary_category: ClassificationCategory | null
  tertiary_category: ClassificationCategory | null
}

interface EmployerBucket {
  employerKey: string
  employerName: string
  impactSummary: string
  roleCount: number
  existingClassification: string
}

function normalizeEmployerKey(value: unknown): string {
  return String(value ?? '').trim().toLowerCase()
}

/** Jobs of one company (or one job), with the employer record they share. */
export interface ClassificationEmployerEntry {
  companyName: string
  employer: ScrapedEmployer | undefined
  roleCount: number
}

function getRequestDelayMs(): number {
  return Math.max(0, Number(getClassificationEnvValue('DELAY_MS') ?? DEFAULT_REQUEST_DELAY_MS))
}

function getMaxEmployers(): number {
  return Math.max(0, Number(getClassificationEnvValue('MAX_EMPLOYERS') ?? DEFAULT_MAX_EMPLOYERS))
}

function getRequestTimeoutMs(): number {
  return Math.max(1_000, Number(getClassificationEnvValue('TIMEOUT_MS') ?? DEFAULT_REQUEST_TIMEOUT_MS))
}

function getMaxRequestAttempts(): number {
  return Math.max(1, Number(getClassificationEnvValue('MAX_ATTEMPTS') ?? DEFAULT_MAX_REQUEST_ATTEMPTS))
}

function getRetryDelayMs(): number {
  const configuredDelay = Math.max(0, Number(getClassificationEnvValue('RETRY_DELAY_MS') ?? DEFAULT_RETRY_DELAY_MS))
  return configuredDelay
}

function ensureClassificationColumns(): void {
  const db = getCacheDb()
  const columns = db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>
  const existingColumns = new Set(columns.map((column) => String(column.name ?? '')))

  if (!existingColumns.has('classification_json')) {
    db.exec('ALTER TABLE scraped_employer_cache ADD COLUMN classification_json TEXT NOT NULL DEFAULT \'\'')
  }
  if (!existingColumns.has('classification_prompt_version')) {
    db.exec('ALTER TABLE scraped_employer_cache ADD COLUMN classification_prompt_version TEXT NOT NULL DEFAULT \'\'')
  }
  if (!existingColumns.has('classification_updated_at_ms')) {
    db.exec('ALTER TABLE scraped_employer_cache ADD COLUMN classification_updated_at_ms INTEGER NOT NULL DEFAULT 0')
  }
}

function loadExistingClassifications(): Map<string, { classificationJson: string; promptVersion: string }> {
  const db = getCacheDb()
  const rows = db.prepare(`
    SELECT employer_key, classification_json, classification_prompt_version
    FROM scraped_employer_cache
  `).all() as Array<{
    employer_key?: string
    classification_json?: string
    classification_prompt_version?: string
  }>

  return new Map(rows.map((row) => [
    normalizeEmployerKey(row.employer_key),
    {
      classificationJson: String(row.classification_json ?? '').trim(),
      promptVersion: String(row.classification_prompt_version ?? '').trim(),
    },
  ]))
}

function buildEmployerBuckets(entries: Iterable<ClassificationEmployerEntry>): EmployerBucket[] {
  const existingClassifications = loadExistingClassifications()
  const buckets = new Map<string, EmployerBucket>()

  for (const entry of entries) {
    const employerName = String(entry.employer?.name ?? entry.companyName ?? '').trim()
    const employerKey = normalizeEmployerKey(employerName)
    const impactSummary = String(entry.employer?.ai_impact_summary ?? '').trim()
    if (!employerKey || !impactSummary || !isEmployerEligibleForImpactBadge(entry.employer)) {
      continue
    }

    const existing = buckets.get(employerKey)
    if (existing) {
      existing.roleCount += entry.roleCount
      continue
    }

    const cachedClassification = existingClassifications.get(employerKey)
    const hasCurrentClassification = cachedClassification?.promptVersion === CLASSIFICATION_PROMPT_VERSION
    buckets.set(employerKey, {
      employerKey,
      employerName,
      impactSummary,
      roleCount: entry.roleCount,
      existingClassification: hasCurrentClassification ? cachedClassification.classificationJson : '',
    })
  }

  return Array.from(buckets.values()).sort(
    (left, right) => right.roleCount - left.roleCount || left.employerName.localeCompare(right.employerName),
  )
}

function buildClassificationPrompt(bucket: EmployerBucket): string {
  const categories = CATEGORY_OPTIONS.map((category) => `- ${category}`).join('\n')
  return `Classify this employer for Job Search for Good.

Categories:
${categories}

Return JSON with one required primary_category, plus optional secondary_category and tertiary_category only when useful. Every category must be distinct. Use null for optional categories that do not apply.

Input:
Company: ${bucket.employerName}
Mission: ${bucket.impactSummary.slice(0, 1000)}`
}

function extractJsonObject(text: string): string {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i)?.[1]?.trim()
  if (fenced) {
    return fenced
  }

  const start = text.indexOf('{')
  const end = text.lastIndexOf('}')
  if (start < 0 || end <= start) {
    throw new Error('Gemini classification response did not contain a JSON object')
  }
  return text.slice(start, end + 1)
}

function parseClassification(text: string): EmployerClassification {
  const parsed = JSON.parse(extractJsonObject(text)) as Record<string, unknown>
  const values = [
    parsed.primary_category,
    parsed.secondary_category,
    parsed.tertiary_category,
  ].filter((value): value is string => typeof value === 'string' && value.trim().length > 0)

  if (!CATEGORY_OPTIONS.includes(parsed.primary_category as ClassificationCategory)) {
    throw new Error('Gemini returned an invalid primary category')
  }
  if (values.length !== new Set(values).size) {
    throw new Error('Gemini returned duplicate categories')
  }
  for (const value of values.slice(1)) {
    if (!CATEGORY_OPTIONS.includes(value as ClassificationCategory)) {
      throw new Error(`Gemini returned an invalid optional category: ${value}`)
    }
  }

  return {
    primary_category: parsed.primary_category as ClassificationCategory,
    secondary_category: parsed.secondary_category == null ? null : parsed.secondary_category as ClassificationCategory,
    tertiary_category: parsed.tertiary_category == null ? null : parsed.tertiary_category as ClassificationCategory,
  }
}

async function classifyEmployer(bucket: EmployerBucket, apiKey: string): Promise<EmployerClassification> {
  const [answer] = await askGeminiNoSearch([buildClassificationPrompt(bucket)], {
    promptVersion: CLASSIFICATION_PROMPT_VERSION,
  })

  if (!answer?.answer) {
    throw new Error('Gemini classification returned an empty answer')
  }

  return parseClassification(answer.answer)
}

function saveClassification(bucket: EmployerBucket, classification: EmployerClassification): void {
  const db = getCacheDb()
  db.prepare(`
    UPDATE scraped_employer_cache
    SET classification_json = ?,
        classification_prompt_version = ?,
        classification_updated_at_ms = ?
    WHERE employer_key = ?
  `).run(
    JSON.stringify(classification),
    CLASSIFICATION_PROMPT_VERSION,
    Date.now(),
    bucket.employerKey,
  )
}

// Batch mode: the notebook asks Google (live calls use the default model too), and answers come back here.
registerAiBatchTask('employer-classification', { model: DEFAULT_GEMINI_MODEL, systemInstruction: '', googleSearch: false })
registerAiBatchAnswerHandler('employer-classification', applyClassificationBatchAnswer)

/** A classification answer from the Gemini Batch API (AiBatchResults.ts); returns why it couldn't be used, or null. */
export function applyClassificationBatchAnswer(batchAnswer: AiBatchAnswer): string | null {
  if (batchAnswer.promptVersion !== CLASSIFICATION_PROMPT_VERSION) {
    return `prompt version ${batchAnswer.promptVersion} is not the current ${CLASSIFICATION_PROMPT_VERSION}`
  }
  let classification: EmployerClassification
  try {
    classification = parseClassification(batchAnswer.answer)
  } catch (error) {
    return String(error instanceof Error ? error.message : error)
  }
  ensureClassificationColumns()
  saveClassification({ employerKey: batchAnswer.key } as EmployerBucket, classification)
  return null
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export function startBackgroundEmployerClassification(jobs: ScrapedJob[]): void {
  startBackgroundEmployerClassificationForEmployers(
    jobs.map((job) => ({ companyName: String(job.company_name ?? ''), employer: job.scrapedEmployer, roleCount: 1 })),
  )
}

let classificationRunning = false

/** Classifies employers from per-company entries (SEARCH_BACKEND=index has no job list). One run at a time. */
export function startBackgroundEmployerClassificationForEmployers(entries: Iterable<ClassificationEmployerEntry>): void {
  if (!EMPLOYER_CLASSIFICATION_ENABLED) {
    console.log(`[EmployerClassification] Skipping: EMPLOYER_CLASSIFICATION_${CLASSIFICATION_ENVIRONMENT}_ENABLED is not set.`)
    return
  }

  if (isLlmBatchAsyncEnabled()) {
    ensureClassificationColumns()
    const buckets = buildEmployerBuckets(entries).filter((bucket) => !bucket.existingClassification)
    const maxEmployers = getMaxEmployers()
    const queue = buckets.slice(0, Math.min(getAiBatchQueueLimit(), maxEmployers > 0 ? maxEmployers : Infinity))
    replaceAiBatchRequests('employer-classification', queue.map((bucket) => ({
      task: 'employer-classification' as const,
      key: bucket.employerKey,
      employerName: bucket.employerName,
      promptVersion: CLASSIFICATION_PROMPT_VERSION,
      prompt: buildClassificationPrompt(bucket),
    })))
    console.log(`[EmployerClassification] Batch mode: queued ${queue.length} of ${buckets.length} employer classification request(s) for the batch notebook.`)
    return
  }

  const apiKey = String(process.env.GEMINI_API_KEY ?? '').trim()
  if (!apiKey) {
    console.warn('[EmployerClassification] Skipping: GEMINI_API_KEY is not configured.')
    return
  }

  if (isGeminiCreditsExhausted()) {
    console.warn('[EmployerClassification] Skipping: Gemini prepayment credits are depleted for this server run.')
    return
  }

  if (classificationRunning) {
    console.log('[EmployerClassification] A run is already in progress; the next pass picks up anything it misses.')
    return
  }

  ensureClassificationColumns()
  const allBuckets = buildEmployerBuckets(entries)
  const buckets = allBuckets.filter((bucket) => !bucket.existingClassification)
  const maxEmployers = getMaxEmployers()
  const queue = maxEmployers > 0 ? buckets.slice(0, maxEmployers) : buckets

  console.log(
    `[EmployerClassification] Queued ${queue.length} employers passing the impact badge bar ` +
    `(skipped existing classifications=${allBuckets.length - buckets.length}, ` +
    `skipped max-employer limit=${buckets.length - queue.length}, role-prioritized, environment=${CLASSIFICATION_ENVIRONMENT.toLowerCase()}, model=${DEFAULT_GEMINI_MODEL}).`,
  )

  classificationRunning = true
  void (async () => {
    let completed = 0
    let failed = 0
    for (const bucket of queue) {
      if (isGeminiCreditsExhausted()) {
        console.warn(`[EmployerClassification] Stopped: Gemini prepayment credits are depleted (${queue.length - completed - failed} employer(s) left).`)
        break
      }
      try {
        const classification = await classifyEmployer(bucket, apiKey)
        saveClassification(bucket, classification)
        completed += 1
        console.log(
          `[EmployerClassification] Saved ${completed}/${queue.length}: ${bucket.employerName} ` +
          `(roles=${bucket.roleCount}, primary=${classification.primary_category})`,
        )
      } catch (error) {
        failed += 1
        console.error(
          `[EmployerClassification] Failed ${bucket.employerName} (roles=${bucket.roleCount}):`,
          error,
        )
      }

      const delayMs = getRequestDelayMs()
      if (delayMs > 0 && completed + failed < queue.length) {
        await sleep(delayMs)
      }
    }

    console.log(`[EmployerClassification] Complete: saved=${completed}, failed=${failed}, total=${queue.length}.`)
  })().catch((error) => {
    console.error('[EmployerClassification] Worker crashed:', error)
  }).finally(() => {
    classificationRunning = false
  })
}
