import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { internTokens } from './TokenRepository.js'

// Everything query matching and resume matching need about a job's words, packed into ONE
// Uint32Array per job. The old layout (a Set of token ids plus four small typed arrays and their
// wrapper objects) cost ~2.2 KB per job; this costs ~0.75 KB, which adds up to gigabytes once
// the pool holds millions of jobs.
//
// Layout:
//   [0]          H — number of search tokens
//   [1, 1 + H)   search token ids (name, company, description, source, tags), sorted, unique
//   then two resume-matching segments, job text then title, each laid out as
//   [count, docLength, token ids (sorted)..., weighted frequencies...]
// Employer stats use the same segment layout on their own (see createTokenSegment).

export const JOB_NAME_WEIGHT = 10
export const DEFAULT_FIELD_WEIGHT = 1

// Search tokens: caps applied to RAW strings BEFORE any toLowerCase / regex processing.
// toLowerCase() on a 500 KB string takes seconds.
const HAYSTACK_FIELD_CAP = 800 // max raw chars from any single field
const HAYSTACK_TOTAL_CAP = 4000 // max raw chars fed to tokenize() in total

const RESUME_TARGET_FIELD_CAP = 6_000
const RESUME_TARGET_TOTAL_CAP = 24_000

const records = new WeakMap<ScrapedJob, Uint32Array>()

/**
 * Safely converts any value to lowercase text
 * Handles null, undefined, and non-string types
 */
export function toSafeText(value: unknown): string {
  if (value === null || value === undefined) {
    return ''
  }
  return String(value).toLowerCase()
}

function capRaw(value: unknown): string {
  const s = String(value ?? '')
  return s.length > HAYSTACK_FIELD_CAP ? s.slice(0, HAYSTACK_FIELD_CAP) : s
}

export function capTargetField(value: unknown): string {
  const text = toSafeText(value)
  return text.length > RESUME_TARGET_FIELD_CAP ? text.slice(0, RESUME_TARGET_FIELD_CAP) : text
}

function buildSearchTokenIds(job: ScrapedJob): number[] {
  const raw = [
    capRaw(job.name),
    capRaw(job.company_name),
    capRaw(job.description),
    capRaw(job.source),
    (job.tags ?? []).map((tag) => capRaw(tag)).join(' '),
  ].join(' ')
  // Final cap on the total to bound tokenize() input regardless of field count.
  const bounded = raw.length > HAYSTACK_TOTAL_CAP ? raw.slice(0, HAYSTACK_TOTAL_CAP) : raw
  return Array.from(new Set(internTokens(bounded))).sort((a, b) => a - b)
}

interface TokenFrequencies {
  ids: number[]
  freqs: number[]
  docLength: number
}

function countWeightedTokens(fields: Array<{ text: string; weight: number }>): TokenFrequencies {
  const weightedTokenFreqs = new Map<number, number>()
  let docLength = 0
  let processedChars = 0

  for (const field of fields) {
    if (processedChars >= RESUME_TARGET_TOTAL_CAP) break
    const remainingChars = RESUME_TARGET_TOTAL_CAP - processedChars
    const tokens = internTokens(field.text.slice(0, remainingChars))
    processedChars += Math.min(field.text.length, remainingChars)
    for (const token of tokens) {
      weightedTokenFreqs.set(token, (weightedTokenFreqs.get(token) ?? 0) + field.weight)
      docLength += 1
    }
  }

  const ids = Array.from(weightedTokenFreqs.keys()).sort((a, b) => a - b)
  return { ids, freqs: ids.map((token) => weightedTokenFreqs.get(token) ?? 0), docLength }
}

function segmentLength(counts: TokenFrequencies): number {
  return 2 + counts.ids.length * 2
}

function writeSegment(target: Uint32Array, offset: number, counts: TokenFrequencies): void {
  const count = counts.ids.length
  target[offset] = count
  target[offset + 1] = counts.docLength
  for (let index = 0; index < count; index += 1) {
    target[offset + 2 + index] = counts.ids[index]
    target[offset + 2 + count + index] = counts.freqs[index]
  }
}

/** A standalone segment (used for employer stats, which are shared by employer name). */
export function createTokenSegment(fields: Array<{ text: string; weight: number }>): Uint32Array {
  const counts = countWeightedTokens(fields)
  const segment = new Uint32Array(segmentLength(counts))
  writeSegment(segment, 0, counts)
  return segment
}

function buildJobTokenRecord(job: ScrapedJob): Uint32Array {
  const searchIds = buildSearchTokenIds(job)
  const jobCounts = countWeightedTokens([
    { text: capTargetField(job.name), weight: JOB_NAME_WEIGHT },
    { text: capTargetField(job.description), weight: DEFAULT_FIELD_WEIGHT },
    { text: capTargetField(job.type), weight: DEFAULT_FIELD_WEIGHT },
  ])
  const titleCounts = countWeightedTokens([{ text: capTargetField(job.name), weight: JOB_NAME_WEIGHT }])

  const record = new Uint32Array(1 + searchIds.length + segmentLength(jobCounts) + segmentLength(titleCounts))
  record[0] = searchIds.length
  record.set(searchIds, 1)
  const jobOffset = 1 + searchIds.length
  writeSegment(record, jobOffset, jobCounts)
  writeSegment(record, jobOffset + segmentLength(jobCounts), titleCounts)
  return record
}

/** The job's packed token record, built on first use and kept for the job object's lifetime. */
export function getJobTokenRecord(job: ScrapedJob): Uint32Array {
  let record = records.get(job)
  if (record === undefined) {
    record = buildJobTokenRecord(job)
    records.set(job, record)
  }
  return record
}

/** The record if it was already built (for cache-hit telemetry), without building it. */
export function peekJobTokenRecord(job: ScrapedJob): Uint32Array | undefined {
  return records.get(job)
}

function binarySearch(data: Uint32Array, start: number, count: number, tokenId: number): number {
  let left = start
  let right = start + count - 1
  while (left <= right) {
    const middle = (left + right) >> 1
    const current = data[middle]
    if (current === tokenId) return middle - start
    if (current < tokenId) left = middle + 1
    else right = middle - 1
  }
  return -1
}

export function recordHasSearchToken(record: Uint32Array, tokenId: number): boolean {
  return tokenId >= 0 && binarySearch(record, 1, record[0], tokenId) >= 0
}

export function jobSegmentOffset(record: Uint32Array): number {
  return 1 + record[0]
}

export function titleSegmentOffset(record: Uint32Array): number {
  const jobOffset = 1 + record[0]
  return jobOffset + 2 + record[jobOffset] * 2
}

export function segmentCount(data: Uint32Array, offset: number): number {
  return data[offset]
}

export function segmentDocLength(data: Uint32Array, offset: number): number {
  return data[offset + 1]
}

export function segmentTokenId(data: Uint32Array, offset: number, index: number): number {
  return data[offset + 2 + index]
}

export function segmentFrequency(data: Uint32Array, offset: number, index: number): number {
  return data[offset + 2 + data[offset] + index]
}

/** Index of tokenId within the segment, or -1. */
export function findSegmentToken(data: Uint32Array, offset: number, tokenId: number): number {
  return binarySearch(data, offset + 2, data[offset], tokenId)
}
