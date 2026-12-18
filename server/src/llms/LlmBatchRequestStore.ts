import path from 'node:path'
import { promises as fs } from 'node:fs'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

// The AI requests the server wants answered, for the Gemini Batch API. In batch mode (the default) the
// server calls no AI itself: it writes each request to cache/ai_batch/queue.jsonl (one JSON object a line:
// task, key, employer, prompt version, prompt), and each task's model, system instruction and Google Search
// setting to cache/ai_batch/manifest.json. The notebook (server/notebooks/ai_batch.ipynb) sends them to
// Google in batches, writes the answers to the cache database (ai_batch_items), and AiBatchResults.ts
// applies them to the employer records. LLM_BATCH_ASYNC_ENABLED=false switches back to live calls.

/** What an AI request is for: each has its own model, prompt and result handler. */
export type AiBatchTask = 'company-ai' | 'employer-classification'

export interface AiBatchRequest {
  task: AiBatchTask
  /** One request per employer and task: the employer's key (lower-cased name). */
  key: string
  employerName: string
  promptVersion: string
  prompt: string
  /** Someone asked for it (not the background pass): it stays queued through the passes, and is sent first. */
  asked?: boolean
}

export interface AiBatchTaskConfig {
  model: string
  systemInstruction: string
  /** Gemini's own Google Search tool (billed per query, not discounted in batch). */
  googleSearch: boolean
  /**
   * Search the web first, through an ethical search API, and put the results in the prompt (python/search_first.py).
   * profile: a named research setup (search_first.RESEARCH_PROFILES, e.g. 'review_rich'); evidence: the evidence
   * section's instructions ('scorecard': summaries cite [n]).
   */
  searchFirst?: { provider: string; oneRequest: boolean; profile?: string; evidence?: string }
  /** JSON mode: the answer is valid JSON of this schema (Gemini's OpenAPI subset); not available with googleSearch. */
  responseSchema?: Record<string, unknown>
  /** Sampling temperature (unset: the model's default, 1.0 for Gemini); the batch notebook sends it too. */
  temperature?: number
}

const LLM_BATCH_ASYNC_ENABLED = process.env.LLM_BATCH_ASYNC_ENABLED !== 'false'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
export const AI_BATCH_DIR = process.env.AI_BATCH_DIR?.trim() || path.resolve(moduleDir, '../../cache/ai_batch')
const QUEUE_FILE = path.join(AI_BATCH_DIR, 'queue.jsonl')
const MANIFEST_FILE = path.join(AI_BATCH_DIR, 'manifest.json')
// Rewrites of the queue file wait this long, so a burst of queued requests writes it once.
const WRITE_DEBOUNCE_MS = 2_000
// Requests queued per task at most (a company AI prompt is ~6 KB): the ones first in the background pass's
// order (most open roles first). Each pass after the search index is maintained tops the queue back up.
const QUEUE_LIMIT_PER_TASK = Math.max(1, Number(process.env.AI_BATCH_QUEUE_MAX ?? 20_000) || 20_000)

// A queued request as kept: its fields without the prompt, and its queue-file line (JSON and newline) as UTF-8 bytes
// (2026-10-17, the server optimizer: 20,000 prompts of ~42,000 characters, all with characters past Latin-1 so two bytes
// each in a JS string, held ~1.6 GB of the heap; as UTF-8 they're ~0.8 GB, outside it). The line is the JSON.stringify of
// the request as it was set, so the file is written byte for byte as before.
interface StoredRequest extends Omit<AiBatchRequest, 'prompt'> { line: Buffer }
const requests = new Map<string, StoredRequest>()

function stored(request: AiBatchRequest): StoredRequest {
  const { prompt: _prompt, ...fields } = request
  return { ...fields, line: Buffer.from(`${JSON.stringify(request)}\n`, 'utf8') }
}
const taskConfigs = new Map<AiBatchTask, AiBatchTaskConfig>()
let loaded = false
let writeTimer: NodeJS.Timeout | null = null
let writeTail: Promise<void> = Promise.resolve()

function requestId(task: AiBatchTask, key: string): string {
  return `${task}:${key}`
}

function normalizeRequest(entry: AiBatchRequest): AiBatchRequest | null {
  const key = String(entry.key ?? '').trim()
  const prompt = String(entry.prompt ?? '').trim()
  if (!key || !prompt || (entry.task !== 'company-ai' && entry.task !== 'employer-classification')) {
    return null
  }
  return {
    task: entry.task,
    key,
    employerName: String(entry.employerName ?? '').trim() || key,
    promptVersion: String(entry.promptVersion ?? '').trim(),
    prompt,
    ...(entry.asked ? { asked: true } : {}),
  }
}

/** Requests queued before a restart stay queued until the background pass rewrites the queue. */
function ensureLoaded(): void {
  if (loaded) {
    return
  }
  loaded = true
  try {
    // Line by line from the bytes: a full queue (20,000 prompts of ~25 KB) is longer than V8's longest string.
    const bytes = readFileSync(QUEUE_FILE)
    for (let start = 0; start < bytes.length;) {
      const newline = bytes.indexOf(10, start)
      const end = newline < 0 ? bytes.length : newline
      const line = bytes.toString('utf8', start, end)
      start = end + 1
      if (!line.trim()) {
        continue
      }
      const request = normalizeRequest(JSON.parse(line) as AiBatchRequest)
      if (request) {
        requests.set(requestId(request.task, request.key), stored(request))
      }
    }
  } catch {
    // No queue yet, or an unreadable one: start empty.
  }
}

async function writeQueue(): Promise<void> {
  await fs.mkdir(AI_BATCH_DIR, { recursive: true })
  // Written in pieces: joined into one string, a full queue (20,000 prompts of ~25 KB) is longer than V8's longest
  // string ("RangeError: Invalid string length"), and every write failed (2026-10-02).
  const file = await fs.open(`${QUEUE_FILE}.tmp`, 'w')
  try {
    let piece: Buffer[] = []
    let pieceLength = 0
    for (const request of requests.values()) {
      piece.push(request.line)
      pieceLength += request.line.length
      if (pieceLength >= 8_000_000) {
        await file.write(Buffer.concat(piece))
        piece = []
        pieceLength = 0
      }
    }
    if (piece.length > 0) await file.write(Buffer.concat(piece))
  } finally {
    await file.close()
  }
  await fs.rename(`${QUEUE_FILE}.tmp`, QUEUE_FILE)
  const manifest = {
    writtenAt: new Date().toISOString(),
    requests: requests.size,
    byTask: Object.fromEntries(Array.from(taskConfigs.keys(), (task) => [task, Array.from(requests.values()).filter((request) => request.task === task).length])),
    tasks: Object.fromEntries(taskConfigs),
  }
  await fs.writeFile(`${MANIFEST_FILE}.tmp`, JSON.stringify(manifest, null, 2), 'utf8')
  await fs.rename(`${MANIFEST_FILE}.tmp`, MANIFEST_FILE)
}

function scheduleWrite(): void {
  if (writeTimer) {
    return
  }
  writeTimer = setTimeout(() => {
    writeTimer = null
    writeTail = writeTail.then(writeQueue).catch((error) => {
      console.error('[AiBatchQueue] Failed to write the AI request queue:', error)
    })
  }, WRITE_DEBOUNCE_MS)
}

export function isLlmBatchAsyncEnabled(): boolean {
  return LLM_BATCH_ASYNC_ENABLED
}

export function getLlmBatchRequestsFilePath(): string {
  return QUEUE_FILE
}

/** How many requests of one task the queue holds at most (AI_BATCH_QUEUE_MAX, default 20,000). */
export function getAiBatchQueueLimit(): number {
  return QUEUE_LIMIT_PER_TASK
}

/** A task's model, system instruction and search setting, written to the manifest for the notebook. */
export function registerAiBatchTask(task: AiBatchTask, config: AiBatchTaskConfig): void {
  taskConfigs.set(task, config)
}

/**
 * Replaces the background pass's queued requests of one task with its new list, the first ones up to the
 * limit. Requests someone asked for stay.
 */
export function replaceAiBatchRequests(task: AiBatchTask, entries: AiBatchRequest[]): void {
  ensureLoaded()
  for (const [id, request] of requests) {
    if (request.task === task && !request.asked) {
      requests.delete(id)
    }
  }
  let queued = 0
  for (const entry of entries) {
    const request = normalizeRequest({ ...entry, task, asked: false })
    if (!request || queued >= QUEUE_LIMIT_PER_TASK) {
      continue
    }
    const id = requestId(task, request.key)
    const existing = requests.get(id)
    if (existing?.asked) {
      // The pass's prompt is the newer one; it stays an asked request.
      requests.set(id, stored({ ...request, asked: true }))
    } else if (!existing) {
      requests.set(id, stored(request))
      queued += 1
    }
  }
  scheduleWrite()
}

/** Queues one request (a user asked for an employer's AI), replacing an older one for the same employer. */
export function queueAiBatchRequest(entry: AiBatchRequest): void {
  ensureLoaded()
  const request = normalizeRequest({ ...entry, asked: true })
  if (!request) {
    return
  }
  requests.set(requestId(request.task, request.key), stored(request))
  scheduleWrite()
}

/**
 * Drops a task's queued requests written for another prompt version than `promptVersion` (after a prompt switch they
 * would be sent with the new prompt's model and schema). Returns how many were dropped.
 */
export function dropAiBatchRequestsOfOtherVersions(task: AiBatchTask, promptVersion: string): number {
  ensureLoaded()
  let dropped = 0
  for (const [id, request] of requests) {
    if (request.task === task && request.promptVersion !== promptVersion) {
      requests.delete(id)
      dropped += 1
    }
  }
  if (dropped > 0) {
    console.log(`[AiBatchQueue] Dropped ${dropped} queued ${task} request(s) for another prompt version than ${promptVersion}.`)
    scheduleWrite()
  }
  return dropped
}

/** Drops a request once its answer is applied. */
export function dropAiBatchRequest(task: AiBatchTask, key: string): void {
  ensureLoaded()
  if (requests.delete(requestId(task, key))) {
    scheduleWrite()
  }
}

/** Writes any pending change now (shutdown, tests). */
export async function flushAiBatchQueue(): Promise<void> {
  if (writeTimer) {
    clearTimeout(writeTimer)
    writeTimer = null
    writeTail = writeTail.then(writeQueue)
  }
  await writeTail
}
