import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { internTokens, lookupToken, tokenize } from './TokenRepository.js'
import {
  DEFAULT_FIELD_WEIGHT,
  JOB_NAME_WEIGHT,
  capTargetField,
  createTokenSegment,
  findSegmentToken,
  getJobTokenRecord,
  jobSegmentOffset,
  segmentCount,
  segmentDocLength,
  segmentFrequency,
  segmentTokenId,
  titleSegmentOffset,
} from './JobTokenRecord.js'

export { tokenize } from './TokenRepository.js'

const RESUME_MATCH_BM25_ENABLED = String(process.env.RESUME_MATCH_BM25_ENABLED ?? '').toLowerCase() === 'true'
const BM25_K1 = 1.2
const BM25_B = 0.75
const BM25_AVG_DOC_LENGTH = 400

export { toSafeText } from './JobTokenRecord.js'

/**
 * Resume matching and text similarity functionality
 * Handles tokenization, normalization, and resume score calculation
 */

/**
 * Calculates overlap score between source tokens and target text
 * Uses a weighted combination of coverage and hit saturation metrics
 * 
 * Scoring logic:
 * - Coverage: percentage of source tokens found in target
 * - Hit saturation: balance between hits and noise (hits + 5)
 * - Final score: 35% coverage + 65% hit saturation (emphasizes quality over quantity)
 * 
 * @param sourceTokens - Tokens from the search/resume query
 * @param targetText - Text to search within (job description, etc)
 * @returns Score between 0 and 1
 */
export function overlapScore(sourceTokens: string[], targetText: string): number {
  if (sourceTokens.length === 0) {
    return 0
  }

  const uniqueSourceTokens = Array.from(new Set(sourceTokens))
  const targetTokens = new Set(internTokens(targetText))
  if (targetTokens.size === 0) {
    return 0
  }

  let hits = 0
  for (const token of uniqueSourceTokens) {
    const tokenId = lookupToken(token)
    if (tokenId >= 0 && targetTokens.has(tokenId)) {
      hits += 1
    }
  }

  const coverage = hits / uniqueSourceTokens.length
  const hitSaturation = hits / (hits + 5)
  return Math.min(1, coverage * 0.35 + hitSaturation * 0.65) * 2
}

/**
 * Calculates the resume score for a job based on resume content matching
 * 
 * Combines resume text and creates a searchable target from job details,
 * then calculates overlap score
 * 
 * @param job - The job to score
 * @param resumeText - User's resume text
 * @returns Resume match score between 0 and 1
 */
// A job's own text and title stats live in its packed token record (JobTokenRecord.ts), built
// once per job. Employer stats (name + AI summaries) are shared by employer name.
const employerTargetStatsCache = new Map<string, Uint32Array>()

function normalizeEmployerKey(name: unknown): string {
  return String(name ?? '').trim().toLowerCase()
}

function getEmployerTargetStats(job: ScrapedJob): Uint32Array {
  const employer = job.scrapedEmployer
  const key = normalizeEmployerKey(employer?.name || job.company_name)
  if (!key) {
    return createTokenSegment([])
  }

  const cached = employerTargetStatsCache.get(key)
  if (cached !== undefined) return cached

  const stats = createTokenSegment([
    { text: capTargetField(employer?.name || job.company_name), weight: DEFAULT_FIELD_WEIGHT },
    { text: capTargetField(employer?.ai_impact_summary || ''), weight: DEFAULT_FIELD_WEIGHT },
    { text: capTargetField(employer?.ai_summary || ''), weight: DEFAULT_FIELD_WEIGHT },
    { text: capTargetField(employer?.ai_red_flag_summary || ''), weight: DEFAULT_FIELD_WEIGHT },
    { text: capTargetField(employer?.employeeQualityOfLifeSummary || ''), weight: DEFAULT_FIELD_WEIGHT },
  ])
  employerTargetStatsCache.set(key, stats)
  return stats
}

export function warmJobResumeTargetStats(job: ScrapedJob): void {
  getJobTokenRecord(job)
  getEmployerTargetStats(job)
}

export function warmResumeTargetStatsCache(jobs: ScrapedJob[]): void {
  for (const job of jobs) {
    warmJobResumeTargetStats(job)
  }
}

/**
 * SEARCH_BACKEND=index: scores light jobs (built from the search index, no description loaded) from
 * their index haystack; returns undefined for any other job. Registered by the search index runtime.
 */
export type IndexedResumeScorer = (job: ScrapedJob, resumeText: string) => number | undefined
let indexedResumeScorer: IndexedResumeScorer | null = null
const TOKENLESS_INDEXED = String(process.env.RESUME_TOKENLESS_INDEXED ?? 'true').toLowerCase() !== 'false'

export function setIndexedResumeScorer(scorer: IndexedResumeScorer | null): void {
  indexedResumeScorer = scorer
}

// Resume score cache — populated on the first search with a given resume,
// then reused for all subsequent searches until the resume changes.
// Keyed on job.source_url so it survives pagination changes.
const resumeScoreCache: { fingerprint: string; scores: Map<string, number> } = {
  fingerprint: '',
  scores: new Map(),
}

/** ~2 pages — cap applied server-side as a safety net even if client already truncates */
const RESUME_MAX_CHARS = 6000

function calculateTitlePenaltyMultiplier(sourceTokens: string[], record: Uint32Array, titleOffset: number): number {
  const titleCount = segmentCount(record, titleOffset)
  let titleMissPenalty = 0
  for (let index = 0; index < titleCount; index += 1) {
    const tokenId = segmentTokenId(record, titleOffset, index)
    if (!sourceTokens.some((token) => lookupToken(token) === tokenId)) {
      titleMissPenalty += JOB_NAME_WEIGHT
    }
  }

  if (titleCount === 0) {
    return 1
  }

  const maxPenalty = titleCount * JOB_NAME_WEIGHT
  return Math.max(0, 1 - titleMissPenalty / maxPenalty)
}

function calculateOverlapResumeScore(sourceTokens: string[], record: Uint32Array, employer: Uint32Array): number {
  const jobOffset = jobSegmentOffset(record)
  const titleOffset = titleSegmentOffset(record)
  const sourceIds = sourceTokens.map(lookupToken)
  let weightedHits = 0
  for (const tokenId of sourceIds) {
    if (tokenId < 0 || (findSegmentToken(record, jobOffset, tokenId) < 0 && findSegmentToken(employer, 0, tokenId) < 0)) {
      continue
    }
    weightedHits += findSegmentToken(record, titleOffset, tokenId) >= 0 ? JOB_NAME_WEIGHT : DEFAULT_FIELD_WEIGHT
  }

  const titlePenaltyMultiplier = calculateTitlePenaltyMultiplier(sourceTokens, record, titleOffset)
  const coverage = weightedHits / Math.max(1, weightedHits + (segmentCount(record, titleOffset) * JOB_NAME_WEIGHT))
  const hitSaturation = weightedHits / (weightedHits + 5)
  const raw = Math.min(1, coverage * 0.35 + hitSaturation * 0.65) * 2
  return Math.min(1, raw * 0.74 * titlePenaltyMultiplier)
}

function calculateBm25ResumeScore(sourceTokens: string[], record: Uint32Array, employer: Uint32Array): number {
  const jobOffset = jobSegmentOffset(record)
  const titleOffset = titleSegmentOffset(record)
  const docLength = segmentDocLength(record, jobOffset) + segmentDocLength(employer, 0)
  const docLengthNorm = 1 - BM25_B + BM25_B * (docLength / BM25_AVG_DOC_LENGTH)
  const titlePenaltyMultiplier = calculateTitlePenaltyMultiplier(sourceTokens, record, titleOffset)
  let matchedTerms = 0
  let bm25Sum = 0

  for (const token of sourceTokens) {
    const tokenId = lookupToken(token)
    if (tokenId < 0) continue
    const jobIndex = findSegmentToken(record, jobOffset, tokenId)
    const employerIndex = findSegmentToken(employer, 0, tokenId)
    const termFrequency =
      (jobIndex >= 0 ? segmentFrequency(record, jobOffset, jobIndex) : 0)
      + (employerIndex >= 0 ? segmentFrequency(employer, 0, employerIndex) : 0)
    if (termFrequency <= 0) {
      continue
    }

    matchedTerms += 1
    const tokenWeight = findSegmentToken(record, titleOffset, tokenId) >= 0 ? JOB_NAME_WEIGHT : DEFAULT_FIELD_WEIGHT
    const adjustedFrequency = termFrequency * tokenWeight
    bm25Sum += (adjustedFrequency * (BM25_K1 + 1)) / (adjustedFrequency + BM25_K1 * docLengthNorm)
  }

  if (matchedTerms === 0) {
    return 0
  }

  const coverage = matchedTerms / sourceTokens.length
  const normalizedBm25 = Math.min(1, bm25Sum / (sourceTokens.length * (BM25_K1 + 1)))
  return Math.min(1, (coverage * 0.45 + normalizedBm25 * 0.55) * 1.35 * titlePenaltyMultiplier)
}

export function calculateResumeScore(job: ScrapedJob, resumeText: string, shouldLog = false, precomputedTokens?: string[]): number {
  // precomputedTokens should already be deduplicated by the caller (e.g. Array.from(new Set(...)))
  const cappedResume = resumeText.length > RESUME_MAX_CHARS ? resumeText.slice(0, RESUME_MAX_CHARS) : resumeText
  const sourceTokens = precomputedTokens ?? Array.from(new Set(tokenize(cappedResume)))
  // 2026-10-18 (agent/resume-improver-log.md round 7): tokenize keeps only a-z and 0-9, so a résumé written without them
  // (full-width letters from some PDFs and East Asian word processors, Chinese, Japanese, Korean) has no tokens here and
  // scored 0 on every job, though the index's scorer reads it (searchText folds full width and splits CJK). Now such a
  // résumé still goes to the index's scorer, and the score cache's fingerprint also holds the text's length and ends,
  // so two token-less résumés don't share scores. RESUME_TOKENLESS_INDEXED=false: as before.
  if (sourceTokens.length === 0 && !(TOKENLESS_INDEXED && indexedResumeScorer && cappedResume.trim() !== '')) {
    return 0
  }

  const scorerKey = RESUME_MATCH_BM25_ENABLED ? 'bm25' : 'overlap'
  // Detect resume changes via a cheap fingerprint and clear the score cache when it differs.
  const textKey = TOKENLESS_INDEXED ? `|${cappedResume.length}|${cappedResume.slice(0, 32)}|${cappedResume.slice(-32)}` : ''
  const fingerprint = `${scorerKey}|${sourceTokens.length}|${sourceTokens[0] ?? ''}|${sourceTokens[Math.floor(sourceTokens.length / 2)] ?? ''}|${sourceTokens[sourceTokens.length - 1] ?? ''}${textKey}`
  if (fingerprint !== resumeScoreCache.fingerprint) {
    resumeScoreCache.fingerprint = fingerprint
    resumeScoreCache.scores.clear()
  }

  const jobKey = String(job.source_url ?? '')
  if (jobKey && resumeScoreCache.scores.has(jobKey)) {
    return resumeScoreCache.scores.get(jobKey)!
  }

  const indexedScore = indexedResumeScorer?.(job, cappedResume)
  if (indexedScore !== undefined) {
    if (jobKey) resumeScoreCache.scores.set(jobKey, indexedScore)
    return indexedScore
  }

  const record = getJobTokenRecord(job)
  const employer = getEmployerTargetStats(job)
  if (segmentCount(record, jobSegmentOffset(record)) === 0 && segmentCount(employer, 0) === 0) {
    if (jobKey) resumeScoreCache.scores.set(jobKey, 0)
    return 0
  }

  const score = RESUME_MATCH_BM25_ENABLED
    ? calculateBm25ResumeScore(sourceTokens, record, employer)
    : calculateOverlapResumeScore(sourceTokens, record, employer)

  if (jobKey) {
    resumeScoreCache.scores.set(jobKey, score)
  }

  if (shouldLog) {
    console.log('Resume score calculated:', {
      jobName: job.name,
      algorithm: scorerKey,
      resumeTokenCount: sourceTokens.length,
      score,
    })
  }
  return score
}
