import path from 'node:path'
import { promises as fs } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  countLlmAnswers,
  hasLlmAnswers,
  readLlmAnswer,
  upsertLlmAnswer,
} from '../database/CacheDatabase.js'
import {
  recordDatabaseRead,
  recordDatabaseWrite,
  recordHybridCacheFlow,
  registerDatabasePath,
} from '../utils/CacheIoTelemetry.js'
import { CACHE_DB_FILE } from '../database/CacheDatabase.js'
import { decodeLegacyCachePayload } from '../utils/LegacyCacheDecode.js'
import { isSqlOnlyCacheLoadingEnabled } from '../utils/SqlOnlyCacheLoading.js'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const CACHE_FILE_PATH = path.resolve(__dirname, '../../cache/llmanswers.json')
registerDatabasePath(CACHE_FILE_PATH, 'sqlite', CACHE_DB_FILE)

export const LEGACY_PROMPT_VERSION = '1.0'

// Answers live in SQLite (llm_answer_cache, keyed by question and prompt version) and are read one at a
// time when asked for; nothing is kept in memory. The legacy JSON file is imported once, when the table
// is empty.

let legacyImport: Promise<void> | null = null

function ensureLegacyAnswersImported(): Promise<void> {
  if (!legacyImport) {
    legacyImport = importLegacyAnswersIfEmpty()
  }
  return legacyImport
}

async function importLegacyAnswersIfEmpty(): Promise<void> {
  try {
    // 2026-10-17 (the server optimizer): whether there's any, not how many (the count read every row at each start).
    if (hasLlmAnswers()) {
      recordDatabaseRead(CACHE_FILE_PATH, true)
      recordHybridCacheFlow(CACHE_FILE_PATH, 'db-read-hit')
      return
    }

    recordDatabaseRead(CACHE_FILE_PATH, false)
    recordHybridCacheFlow(CACHE_FILE_PATH, 'db-read-miss')
    if (isSqlOnlyCacheLoadingEnabled()) {
      return
    }

    const raw = await fs.readFile(CACHE_FILE_PATH, 'utf8')
    const parsed = JSON.parse(decodeLegacyCachePayload(raw)) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return
    }

    let imported = 0
    for (const [question, value] of Object.entries(parsed as Record<string, unknown>)) {
      let answer = ''
      let promptVersion = LEGACY_PROMPT_VERSION
      if (typeof value === 'string') {
        answer = value
      } else if (value && typeof value === 'object' && !Array.isArray(value)) {
        const entry = value as Record<string, unknown>
        answer = typeof entry.answer === 'string' ? entry.answer.trim() : ''
        if (typeof entry.promptVersion === 'string' && entry.promptVersion.trim()) {
          promptVersion = entry.promptVersion.trim()
        }
      }
      if (answer) {
        upsertLlmAnswer({ question, promptVersion, answer })
        imported += 1
      }
    }
    if (imported > 0) {
      recordHybridCacheFlow(CACHE_FILE_PATH, 'legacy-read-hit')
      recordDatabaseWrite(CACHE_FILE_PATH)
      recordHybridCacheFlow(CACHE_FILE_PATH, 'db-hydrate-write')
    }
  } catch {
    // No legacy file (the usual case) or an unreadable one: nothing to import.
  }
}

export async function getCachedAnswer(
  question: string,
  promptVersion = LEGACY_PROMPT_VERSION,
): Promise<string | null> {
  const key = question.trim()
  if (!key) {
    return null
  }

  await ensureLegacyAnswersImported()
  return readLlmAnswer(key, promptVersion)
}

export async function setCachedAnswer(
  question: string,
  answer: string,
  promptVersion = LEGACY_PROMPT_VERSION,
): Promise<void> {
  const key = question.trim()
  const value = answer.trim()
  if (!key || !value) {
    return
  }

  await ensureLegacyAnswersImported()
  // Saved straight away: answers arrive one at a time, and the old 10s debounced
  // write lost the latest paid answers whenever the dev server restarted.
  upsertLlmAnswer({ question: key, promptVersion: promptVersion.trim() || LEGACY_PROMPT_VERSION, answer: value })
  recordDatabaseWrite(CACHE_FILE_PATH)
  recordHybridCacheFlow(CACHE_FILE_PATH, 'db-direct-write')
}

/** Makes sure legacy answers are imported; returns how many answers are stored. */
export async function warmLlmAnswerCache(): Promise<number> {
  await ensureLegacyAnswersImported()
  return countLlmAnswers()
}
