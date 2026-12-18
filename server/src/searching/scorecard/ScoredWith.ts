/**
 * What scored an employer, for the medals view's debug block (the owner, 2026-10-10: "add some debug info in the medals view
 * showing which pipeline it was scored with, what weights, and when"): the pipeline version and model (or hand) that wrote
 * the answer and when, when it was applied, the scoring that reads it now (its pipeline version, scorecard, layer weights)
 * and whether hand-read answers are merged in.
 */
import { getCacheDb } from '../../database/connection.js'
import { configFor, scoreWeightFactors, SCORE_NAMES, type ScorecardConfig, type ScoreName } from './CompanyScorecard.js'
import { getEmployerScorecardVersions, type EmployerScorecard } from './EmployerScorecardStore.js'
import { currentVersions } from './ScoringVersions.js'
import { LEGAL_CHECK_COLUMN, NEGATIVES_COLUMN, WORST_COLUMN } from './LegalChecks.js'
import { NUMERIC_MEDAL_KEYS, numberField, type NumericMedalKey } from './NumericMedals.js'

export interface ScoredWith {
  /** The pipeline version that wrote the answer (ai_batch_items.pipeline_version), and the model or 'claude-hand' that wrote it. */
  answerPipeline?: string
  answeredBy?: string
  answeredAt?: string
  /** When the answer was applied to the employer (the scorecard's save). */
  appliedAt?: string
  promptVersion: string
  scorecardVersion: string
  /** The scoring that reads the answer now: the pipeline version its layer was fitted under, and the layer's weights. */
  scoringPipeline?: string
  weights?: Record<ScoreName, number>
  sliderFactors?: Record<ScoreName, number>
  /** Each score's layer: intercept + scale x the scorecard's own score + its table's points. */
  layer?: Record<ScoreName, { intercept: number; scale: number }>
  /** The overall's own points ride in Impact times this. */
  impactCarries?: number
  overall?: number
  handAnswers: boolean
  /**
   * 2026-10-24 (ScoringVersions.ts): the versions stored with the scorecard (scorecard_pipeline_version: the pipeline version
   * its answer is on; scorecard_weights_version: the post-scoring weights that computed its scores) and the current ones.
   */
  storedPipelineVersion?: string
  storedWeightsVersion?: string
  currentPipelineVersion?: string
  currentWeightsVersion?: string
  /**
   * 2026-10-25 (LegalChecks.ts): the legal double check. `evidenceScoredAt` is the date it is compared with (the scorecard's
   * savedAtMs, the day its answer was applied); `legalCheckAt` the day the double check was made (absent: never, or made for
   * another answer); the count of negative statements we attribute to sources and the worst one's severity.
   */
  evidenceScoredAt?: string
  legalCheckAt?: string
  negativesAttributed?: number
  worstNegativeSeverity?: string
  legalCheckCurrent: boolean
  /**
   * 2026-10-25 (N2, NumericMedals.ts): the figure each numeric medal's answer holds beside it (`<question>_number`: the number its
   * fact states, Reach's helped count first), null when unfilled. Absent when the answer holds no such field.
   */
  medalNumbers?: Partial<Record<NumericMedalKey, number | null>>
}

interface Queryable { prepare(sql: string): { get(...args: unknown[]): unknown } }

/** Who wrote an employer's applied answer (a Gemini model, or `claude-hand:READER` for a Claude session's hand answer) and when. */
export interface ScoredBy { by: string; at?: string }

const SCORED_BY_TTL_MS = 5 * 60_000
let scoredByCache: { builtAt: number; byKey: Map<string, ScoredBy> } | null = null

/**
 * Dev builds' per-employer line (the owner, 2026-10-10: "it should show in the dev build on each employer who scored it &
 * when"): the writer and time of each employer's latest applied answer, read in one query and kept 5 minutes. Only called
 * where the server isn't the live site (RedFlagHiding.hidesRedFlagEmployers is false), like the red-flag badge.
 */
export function scoredByOf(employerName: unknown): ScoredBy | undefined {
  const key = String(employerName ?? '').trim().toLowerCase()
  if (!key) return undefined
  if (!scoredByCache || Date.now() - scoredByCache.builtAt > SCORED_BY_TTL_MS) {
    const byKey = new Map<string, ScoredBy>()
    try {
      const rows = (getCacheDb() as unknown as { prepare(sql: string): { all(): unknown[] } }).prepare(`SELECT i.key, i.answered_at_ms, j.model
        FROM ai_batch_items i LEFT JOIN ai_batch_jobs j ON j.local_id = i.local_id
        WHERE i.task = 'company-ai' AND i.applied_at_ms > 0 ORDER BY i.applied_at_ms`).all() as Array<{ key: string; answered_at_ms: number | null; model: string | null }>
      for (const row of rows) byKey.set(row.key, { by: row.model || 'unknown', ...(day(row.answered_at_ms) ? { at: day(row.answered_at_ms) } : {}) })
    } catch {
      // No batch tables (a fresh database): nothing to show.
    }
    scoredByCache = { builtAt: Date.now(), byKey }
  }
  return scoredByCache.byKey.get(key)
}

const day = (ms: unknown) => (typeof ms === 'number' && ms > 0 ? new Date(ms).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : undefined)

export function scoredWith(employerKey: string, scorecard: EmployerScorecard, config: ScorecardConfig, db?: Queryable,
  versions: { pipelineVersion: string; weightsVersion: string } | null = db ? null : storedVersions(employerKey)): ScoredWith {
  const current = currentVersions()
  let row: { pipeline_version?: string | null; answered_at_ms?: number | null; model?: string | null } | undefined
  try {
    const source = db ?? (getCacheDb() as unknown as Queryable)
    row = source.prepare(`SELECT i.pipeline_version, i.answered_at_ms, j.model FROM ai_batch_items i LEFT JOIN ai_batch_jobs j ON j.local_id = i.local_id
      WHERE i.task = 'company-ai' AND i.key = ? AND i.applied_at_ms > 0 ORDER BY i.applied_at_ms DESC LIMIT 1`).get(employerKey) as typeof row
  } catch {
    row = undefined
  }
  let legal: { c?: number; n?: number; w?: string } | undefined
  try {
    legal = (db ?? (getCacheDb() as unknown as Queryable)).prepare(`SELECT ${LEGAL_CHECK_COLUMN} AS c, ${NEGATIVES_COLUMN} AS n, ${WORST_COLUMN} AS w FROM scraped_employer_cache WHERE employer_key = ?`).get(employerKey) as typeof legal
  } catch {
    legal = undefined
  }
  const legalAt = Number(legal?.c) || 0
  const impact = ((scorecard.answers as { impact?: Record<string, unknown> } | undefined)?.impact ?? {}) as Record<string, unknown>
  const medalNumbers: Partial<Record<NumericMedalKey, number | null>> = {}
  for (const question of NUMERIC_MEDAL_KEYS) {
    const field = numberField(question)
    if (Object.prototype.hasOwnProperty.call(impact, field)) medalNumbers[question] = typeof impact[field] === 'number' ? impact[field] as number : null
  }
  // The layer that scored it: since 9.101.0 the one layer for every writer (configFor).
  const layer = configFor(config, scorecard.answers).layer
  return {
    ...(row?.pipeline_version ? { answerPipeline: row.pipeline_version } : {}),
    ...(row?.model ? { answeredBy: row.model } : {}),
    ...(day(row?.answered_at_ms) ? { answeredAt: day(row?.answered_at_ms) } : {}),
    ...(day(scorecard.savedAtMs) ? { appliedAt: day(scorecard.savedAtMs) } : {}),
    promptVersion: scorecard.promptVersion,
    scorecardVersion: scorecard.scorecardVersion,
    ...(layer ? {
      ...(layer.pipelineVersion ? { scoringPipeline: layer.pipelineVersion } : {}),
      weights: layer.weights,
      sliderFactors: scoreWeightFactors(),
      layer: Object.fromEntries(SCORE_NAMES.map((score) => [score, { intercept: layer.scores[score].intercept, scale: layer.scores[score].scale }])) as Record<ScoreName, { intercept: number; scale: number }>,
      impactCarries: layer.overall.factor,
    } : {}),
    ...(typeof scorecard.scores?.overall === 'number' ? { overall: scorecard.scores.overall } : {}),
    handAnswers: Boolean(scorecard.handApplied),
    ...(versions ? { storedPipelineVersion: versions.pipelineVersion, storedWeightsVersion: versions.weightsVersion } : {}),
    ...(day(scorecard.savedAtMs) ? { evidenceScoredAt: day(scorecard.savedAtMs) } : {}),
    ...(legalAt > 0 ? { legalCheckAt: day(legalAt), negativesAttributed: Number(legal?.n) || 0, worstNegativeSeverity: String(legal?.w ?? '') } : {}),
    legalCheckCurrent: legalAt > 0 && legalAt >= (Number(scorecard.savedAtMs) || 0),
    ...(current ? { currentPipelineVersion: current.version, currentWeightsVersion: current.weightsVersion } : {}),
    ...(Object.keys(medalNumbers).length > 0 ? { medalNumbers } : {}),
  }
}

function storedVersions(employerKey: string): { pipelineVersion: string; weightsVersion: string } | null {
  try {
    return getEmployerScorecardVersions(employerKey)
  } catch {
    return null
  }
}
