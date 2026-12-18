/**
 * 9.18.0: answers read by hand from an employer's own evidence, merged into its stored answers after the gate
 * (data/hand_answers.json, written by python/experiments/tools/vibe_server.py; the owner, 2026-10-09: "we're out of gemini
 * credits, so search & score yourself by hand", and 2026-10-10: "yes move this to the server"). For each employer they
 * give the cited organisation type and ownership (a classifier's answer, corrected by hand where plainly wrong), the levels
 * read for its kind of work (whom a staffing firm places people with, what a hospital, maker, builder or insurer mainly
 * does...), whether its records name a venture round, the share of its job ads posting pay, and for the third vibe set
 * (small employers outside the first pool) a whole scorecard read by hand, with the sources it cites that the stored ones
 * lack. Each applies only to the stored answer it was read for (`savedAtMs`): a new answer brings its own evidence.
 */
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { reviewCounts, SCORE_NAMES, type EvidenceSource, type ScorecardAnswers, type ScorecardConfig } from './CompanyScorecard.js'

export interface HandAnswer {
  savedAtMs: number
  answers: Partial<Record<'audit' | 'qualityOfLife' | 'impact', Record<string, unknown>>>
  /** The sources the hand answers cite that the stored answer's sources lack, numbered after them. */
  sources?: EvidenceSource[]
  /** What each part rests on, in words (not served). */
  why?: Record<string, string>
}

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const HAND_FILES = [path.resolve(moduleDir, '../../../data/hand_answers.json'), path.resolve(moduleDir, '../../data/hand_answers.json')]

/**
 * 2026-10-24 (the server version checks): the pipeline version each stored answer (hand or model) is on, as the version
 * census finds it (its `aligned_to`, which may promote an answer to a version whose changes don't touch it)
 * (python/experiments/version_align_2026_10_24/census.py --stamp, refreshed by tools/vibe_server.py whenever it writes the
 * file): today's version when every question and recording rule of today's pipeline holds, else the version that recorded
 * it (`-partial` when that is today's). Bound to the stored answer it was read for (savedAtMs), like the answers.
 */
export interface HandAnswerVersion { savedAtMs: number; pipelineVersion: string }

let loaded: Map<string, HandAnswer> | null = null
let versions: Map<string, HandAnswerVersion> | null = null

function readFile(): void {
  const file = HAND_FILES.find((candidate) => existsSync(candidate))
  const parsed = file ? JSON.parse(readFileSync(file, 'utf8')) as { employers?: Record<string, HandAnswer>; versions?: Record<string, HandAnswerVersion> } : {}
  loaded = new Map(Object.entries(parsed.employers ?? {}))
  versions = new Map(Object.entries(parsed.versions ?? {}))
}

/** Every employer's hand answers, by employer key (read once; a missing file means none). */
export function handAnswers(): Map<string, HandAnswer> {
  if (!loaded) readFile()
  return loaded as Map<string, HandAnswer>
}

/** The pipeline version the census found this stored hand answer on (its savedAtMs), or undefined when it has none for it. */
export function handAnswerVersion(key: string, savedAtMs: unknown): string | undefined {
  if (!versions) readFile()
  const found = versions?.get(key)
  return found && Number(found.savedAtMs) === Number(savedAtMs) && typeof found.pipelineVersion === 'string' ? found.pipelineVersion : undefined
}

/**
 * 2026-11-04: the apply layer runs for days, and the hand-answers file is changed under it (python/reach_follow_figure.py, the
 * number backfill, the census stamp). It reads the file again at the start of each pass; the server reads it once, as before.
 */
export function reloadHandAnswers(): void {
  loaded = null
  versions = null
}

/** For tests: hand answers (and their versions) in place of the file's (null: read the file again). */
export function setHandAnswersForTesting(entries: Record<string, HandAnswer> | null, answerVersions?: Record<string, HandAnswerVersion>): void {
  if (!entries) {
    loaded = null
    versions = null
    return
  }
  loaded = new Map(Object.entries(entries))
  versions = new Map(Object.entries(answerVersions ?? {}))
}

/**
 * The stored answers with the employer's hand answers merged in (each part's fields over the stored ones), and the stored
 * sources with the hand answers' own; the review counts follow the merged quality-of-life answers' cited items. Unchanged
 * when there are none for this stored answer.
 */
export function withHandAnswers(config: ScorecardConfig, key: string, stored: { answers: ScorecardAnswers; sources?: EvidenceSource[]; savedAtMs?: number }):
  { answers: ScorecardAnswers; sources: EvidenceSource[]; applied: boolean } {
  const sources = stored.sources ?? []
  const hand = handAnswers().get(key)
  if (!hand || Number(hand.savedAtMs) !== Number(stored.savedAtMs)) return { answers: stored.answers, sources, applied: false }
  const known = new Set(sources.map((source) => source.n))
  const merged = [...sources, ...(hand.sources ?? []).filter((source) => !known.has(source.n))]
  const answers: ScorecardAnswers = { ...stored.answers }
  for (const part of SCORE_NAMES) {
    const fields = hand.answers[part]
    if (fields && Object.keys(fields).length > 0) answers[part] = { ...(stored.answers?.[part] ?? {}), ...fields }
  }
  if (hand.answers.qualityOfLife && config.reviewEvidence && merged.length > 0) {
    answers.qualityOfLife = { ...answers.qualityOfLife, review_counts: reviewCounts(config, answers.qualityOfLife ?? {}, merged) }
  }
  return { answers, sources: merged, applied: true }
}
