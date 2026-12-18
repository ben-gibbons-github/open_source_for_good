/**
 * The re-balance asserts (2026-10-26, the owner: "we can assert that a medal re-balance did occur, and that then also the server
 * can assert a follow up re-balance to user facing scores and that the user facing rebalance shows up everywhere equally on the
 * server"). guardrails.md, Batch 5. Three asserts, checked by the dev server's start (DevGuardrails.ts) and by
 * `npm run scoring-versions -- report`; the release server also refuses to launch on R1 and R2 (refuseLaunchOnRebalance).
 *
 *   R1 the medal re-balance did occur: rebalance.json's `medal` record, written by python/fit_guard.py at exit of a fit that
 *      changed layer.json, says it was fitted on an aligned pool (census --check --strict passing at fit time), on the current
 *      pipeline version, and that layer.json is still the file it fitted (its fingerprint). It carries the weights version it made.
 *   R2 the follow-up re-balance to user-facing scores: category_balance.json and display_layer.json each carry their own record,
 *      fitted AFTER the medal re-balance and AGAINST it (the medal fingerprint and time it names are the live ones), on an
 *      aligned pool, on the current pipeline version, with a weights version after the medal's, and still the file it fitted.
 *   R3 one user-facing score: every server output path that shows or ranks an employer's scores gives the same user-facing
 *      scores (userFacingScores: getEffectiveUnifiedCompanyAiScores, the display layer and the category balance included) for
 *      the same employer, to within one point (the server stores whole points). Paths that build their own numbers are compared
 *      value by value; paths that call the function are checked in their source (outputSourceChecks).
 *
 *   R4 one curve for every employer (2026-10-26, the owner: "the user facing re-balancing is applied equally to all employers
 *      regardless of type"; "The score curve only": the category balance, a per-type Impact step, is not part of it). (a) the
 *      config and code: the user-facing curve's parameters (display_layer.json's audit and qualityOfLife knots, scorecard.json's
 *      rebalance) hold no entry for an organisation type or category, and the code that applies them does not branch on one;
 *      (b) the data: for sampled employers of every type, the shown Org Health and QoL equal the curve of their pre-curve
 *      scores (one shared curve), and employers of different types with the same pre-curve score show the same score.
 *      Run by the dev server (DevGuardrails.ts), `scoring-versions -- report`, and the release gate's config part.
 *
 * The fingerprint (fingerprint, minifyJson) is the same as python/fit_guard.py's: the file's JSON with whitespace outside strings
 * removed and its weightsVersion member removed, so a stamp or a re-indent never moves it and a weight always does.
 */
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { ScrapedEmployer } from '../../scraping/core/ScrapedEmployer.js'
import { employerHasAnyAiData } from '../../scraping/core/EmployerNameAlias.js'
import scrapedEmployerCache from '../../scraping/core/ScrapedEmployerCache.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { employerAiScore } from '../../searchIndex/jobDocument.js'
import { getEmployerBadgeEligibility } from '../../utils/EmployerBadgeEligibility.js'
import { clearsImpactBadgeBar } from '../EmployerImpactCategoryStore.js'
import { threshold } from './GuardrailThresholds.js'
import { buildJobAiPayload } from '../searchMain/metrics.js'
import { employerScores } from '../searchEmployers/scoreEmployer.js'
import type { EmployerRecord } from '../searchEmployers/EmployerSearchInterfaces.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { userFacingScoresOf } from '../SearchCompanyAiUnified.js'
import { explainScorecard, loadScorecardConfig, SCORE_NAMES, scorecardConfigDir, scoreScorecard, type ScorecardConfig } from './CompanyScorecard.js'
import { isDisplayLayerEnabled, throughKnots } from './DisplayLayer.js'
import { getTypeQuestions, typeOf } from './ScoreLayer.js'
import { comparableVersion, currentVersions, type CurrentVersions } from './ScoringVersions.js'
import { balanced, shown } from '../../server/iomodule/ioOnEmployerScorecard.js'
import type { GuardrailCheck, StoredAnswer } from './DevGuardrails.js'

export const REBALANCE_FILE = 'rebalance.json'
export const USER_FACING_FILES = ['category_balance.json', 'display_layer.json'] as const
/** Whole points: a path's value and the user-facing one may differ by this much (the server stores rounded scores). */
export const SAME_SCORE_TOLERANCE = 1
/** Employers compared with each output path, in key order, evenly spaced over the stored scorecards. */
export const SAMPLE_EMPLOYERS = 200
const EXAMPLES = 20
const isProduction = () => process.env.NODE_ENV === 'production'

// ── The fingerprint (python/fit_guard.py: minify, fingerprint) ─────────────────────────────────────────────────────────────

/** The JSON text with the whitespace outside its strings removed. */
export function minifyJson(text: string): string {
  let out = ''
  let inString = false
  let escaped = false
  for (const ch of text) {
    if (inString) {
      out += ch
      if (escaped) escaped = false
      else if (ch === '\\') escaped = true
      else if (ch === '"') inString = false
      continue
    }
    if (ch === '"') {
      inString = true
      out += ch
      continue
    }
    if (ch === ' ' || ch === '\t' || ch === '\r' || ch === '\n') continue
    out += ch
  }
  return out
}

/** sha256 of a weight file's text without its weightsVersion member (the first one) and its whitespace: see the header. */
export function weightFingerprint(text: string): string {
  return createHash('sha256').update(minifyJson(text).replace(/"weightsVersion":"[^"]*",?/, ''), 'utf8').digest('hex')
}

export function fileFingerprint(file: string): string | null {
  return existsSync(file) ? weightFingerprint(readFileSync(file, 'utf8')) : null
}

// ── The records (rebalance.json) ───────────────────────────────────────────────────────────────────────────────────────────

export interface CensusState { aligned?: boolean; blockers?: number | null; check?: string; mixedPool?: boolean; latestOnly?: boolean }

/**
 * 2026-11-04 (the owner: "the re-balance only affects the latest version in the pool & ignores everything else"; asked again and
 * answered "accept newest-only fits"): a fit that read only the answers on the current pipeline version (fit_guard.newest_keys) counts
 * as fitted on an aligned pool. The record says so (`latestOnly`), and the pipeline version it carries must still be the current one.
 */
export function fittedOnAlignedPool(census: CensusState | undefined | null): boolean {
  return census?.aligned === true || census?.latestOnly === true
}
export interface MedalRecord { at: string; what: string; pipelineVersion: string; weightsVersion: string; fingerprint: string; census: CensusState }
export interface UserFacingRecord extends Omit<MedalRecord, 'what'> {
  what: string
  against: { medalAt: string | null; medalWeightsVersion: string | null; medalFingerprint: string | null }
}
export interface RebalanceRecords { medal: MedalRecord | null; userFacing: Partial<Record<(typeof USER_FACING_FILES)[number], UserFacingRecord>> }

export interface RebalanceOptions {
  /** The weight files' directory (server/prompts/company_ai_v8 by default). */
  dir?: string
  /** The current pipeline version and weights version (the export; the stored answers' versions are not read here). */
  version?: CurrentVersions | null
}

export function readRebalanceRecords(dir: string = scorecardConfigDir()): RebalanceRecords {
  const file = path.join(dir, REBALANCE_FILE)
  if (!existsSync(file)) return { medal: null, userFacing: {} }
  try {
    const parsed = JSON.parse(readFileSync(file, 'utf8')) as Partial<RebalanceRecords>
    return { medal: parsed.medal ?? null, userFacing: parsed.userFacing ?? {} }
  } catch {
    return { medal: null, userFacing: {} }
  }
}

/** Three numbers' order of two weights versions (MAJOR.MINOR.PATCH; pre-release and build metadata ignored). */
export function compareVersions(a: unknown, b: unknown): number {
  const parts = (value: unknown) => comparableVersion(value).split('-')[0].split('.').map((part) => Number.parseInt(part, 10) || 0)
  const x = parts(a)
  const y = parts(b)
  for (let i = 0; i < 3; i += 1) {
    if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) - (y[i] ?? 0)
  }
  return 0
}

const FIX_MEDAL = 'fit the medal points on an aligned pool: census.py --check --strict must pass (python3 python/experiments/version_align_2026_10_24/census.py --check --strict), then the fit through python/fit_guard.py (layer_refit.py apply, type_refit, cond_refit, ...); the fit writes the record at exit'
const FIX_USER = 'after the medal re-balance, refit the user-facing layers on the same pool: python3 python/category_balance.py fit (category_balance.json) and python3 python/experiments/tools/fit_display_layer.py (display_layer.json); each writes its record at exit'

function pipelineMismatch(record: { pipelineVersion?: string }, version: CurrentVersions | null | undefined): string | null {
  if (!version) return 'no current pipeline version (server/prompts/company_ai_v8/pipeline_version.json is missing)'
  return comparableVersion(record.pipelineVersion) === comparableVersion(version.version) ? null
    : `fitted on pipeline ${record.pipelineVersion}, the current one is ${version.version}: align, then re-balance`
}

/** R1: the medal re-balance on record, aligned, on the current pipeline version, and layer.json still the file it fitted. */
export function medalRebalanceCheck(options: RebalanceOptions = {}): GuardrailCheck {
  const dir = options.dir ?? scorecardConfigDir()
  const version = options.version === undefined ? currentVersions() : options.version
  const medal = readRebalanceRecords(dir).medal
  const name = 'R1 medal re-balance'
  if (!medal) {
    return { name, ok: false, summary: 'no medal re-balance on record (rebalance.json has no medal record)',
      lines: ['the medal points were never re-balanced by a fit on an aligned pool, so none of the scores can be asserted to rest on one'], fix: FIX_MEDAL }
  }
  const problems: string[] = []
  if (!fittedOnAlignedPool(medal.census)) {
    problems.push(`the last medal re-balance (${medal.at}, ${medal.what}) was fitted off an aligned pool (census: ${JSON.stringify(medal.census ?? {})})`)
  }
  const pipeline = pipelineMismatch(medal, version)
  if (pipeline) problems.push(`the last medal re-balance (${medal.at}): ${pipeline}`)
  if (fileFingerprint(path.join(dir, 'layer.json')) !== medal.fingerprint) {
    problems.push(`layer.json changed since its medal re-balance (${medal.at}): a change without a fit (a hand edit or bump-weights)`)
  }
  return {
    name, ok: problems.length === 0,
    summary: `medal re-balance of ${medal.at} (pipeline ${medal.pipelineVersion}, weights ${medal.weightsVersion}, aligned ${String(medal.census?.aligned === true)})`,
    lines: problems, ...(problems.length ? { fix: FIX_MEDAL } : {}),
  }
}

/** R2: each user-facing layer's record, after the medal re-balance and against it, aligned, and still the file it fitted. */
export function userFacingRebalanceCheck(options: RebalanceOptions = {}): GuardrailCheck {
  const dir = options.dir ?? scorecardConfigDir()
  const version = options.version === undefined ? currentVersions() : options.version
  const records = readRebalanceRecords(dir)
  const medal = records.medal
  const name = 'R2 user-facing re-balance'
  if (!medal) {
    return { name, ok: false, summary: 'no medal re-balance to follow (rebalance.json has no medal record)', lines: [], fix: FIX_MEDAL }
  }
  const layer = fileFingerprint(path.join(dir, 'layer.json'))
  const problems: string[] = []
  const summaries: string[] = []
  for (const file of USER_FACING_FILES) {
    const record = records.userFacing[file]
    if (!record) {
      problems.push(`${file}: no user-facing re-balance record`)
      continue
    }
    const local: string[] = []
    if (!fittedOnAlignedPool(record.census)) local.push(`fitted off an aligned pool (census: ${JSON.stringify(record.census ?? {})})`)
    const pipeline = pipelineMismatch(record, version)
    if (pipeline) local.push(pipeline)
    if (Date.parse(record.at) < Date.parse(medal.at)) local.push(`fitted (${record.at}) before the medal re-balance it follows (${medal.at})`)
    const against = record.against ?? { medalAt: null, medalWeightsVersion: null, medalFingerprint: null }
    if (against.medalAt !== medal.at || against.medalWeightsVersion !== medal.weightsVersion || against.medalFingerprint !== medal.fingerprint) {
      local.push(`fitted against another medal re-balance (${against.medalAt ?? 'none'}, weights ${against.medalWeightsVersion ?? 'none'}), not the current one (${medal.at}, weights ${medal.weightsVersion})`)
    }
    if (layer !== medal.fingerprint) local.push('the medal weights changed since this fit (layer.json is not the one it was fitted against)')
    if (compareVersions(record.weightsVersion, medal.weightsVersion) <= 0) {
      local.push(`its weights version ${record.weightsVersion} is not after the medal's ${medal.weightsVersion}`)
    }
    if (fileFingerprint(path.join(dir, file)) !== record.fingerprint) local.push('changed since its re-balance record (a change without a fit)')
    for (const line of local) problems.push(`${file}: ${line}`)
    summaries.push(`${file} ${record.at} (weights ${record.weightsVersion}${local.length ? ', not clean' : ''})`)
  }
  return {
    name, ok: problems.length === 0,
    summary: `${summaries.join('; ') || 'no user-facing record'}; after and against the medal re-balance of ${medal.at}`,
    lines: problems, ...(problems.length ? { fix: FIX_USER } : {}),
  }
}

// ── R3: one user-facing score on every output path ────────────────────────────────────────────────────────────────────────

export interface ShownScores { audit: number; impact: number; qualityOfLife: number }

/**
 * The user-facing scores of an employer: the one function every output path must match. It is getEffectiveUnifiedCompanyAiScores
 * without `raw` (the display layer on Org Health and Quality of Life, the category balance on Impact).
 */
export function userFacingScores(employer: ScrapedEmployer | null | undefined): ShownScores {
  const effective = getEffectiveUnifiedCompanyAiScores(employer)
  return { audit: effective.auditScore, impact: effective.impactScore, qualityOfLife: effective.qualityOfLifeScore }
}

/** The badge bar's verdict on shown numbers (EmployerBadgeEligibility's rule). */
function shownBadgeBar(scores: ShownScores): boolean {
  return scores.impact >= threshold('impact_badge_min_impact') && (scores.audit + scores.qualityOfLife + scores.impact) / 3 >= threshold('impact_badge_min_average')
}

/** The category tiles' bar's verdict on shown numbers (EmployerImpactCategoryStore.clearsImpactBadgeBar, 9.125.0). */
function shownTileBar(scores: ShownScores): boolean {
  return scores.impact >= threshold('impact_tile_min_impact') && (scores.audit + scores.qualityOfLife + scores.impact) / 3 >= threshold('impact_tile_min_average')
}

/**
 * Every user-facing surface (the owner, 2026-10-26: "everywhere on the user facing site uses the same scores"). Each names the
 * server files that feed it; the values are read through the real exported function (or the socket's own builder, by source).
 * guardrails.md lists the exact functions per surface.
 */
export interface UserFacingSurface { id: string; surface: string; feeds: string[] }
export const USER_FACING_SURFACES: UserFacingSurface[] = [
  { id: 'search.index', surface: 'searching: the search index order (the level each job sorts by)',
    feeds: ['searchIndex/jobDocument.ts', 'searchIndex/searchIndexRuntime.ts', 'searchIndex/SearchIndexStore.ts'] },
  { id: 'search.jobPayload', surface: 'searching: job results (the ranked job payload: its audit, impact and QoL)',
    feeds: ['searching/searchMain/metrics.ts', 'searching/searchMain/ranking.ts', 'searching/SearchMain.ts'] },
  { id: 'search.employers', surface: 'searching: employer search (the employers:search results and their order)',
    feeds: ['searching/searchEmployers/scoreEmployer.ts', 'server/iomodule/ioOnEmployerSearch.ts'] },
  { id: 'ui.jobTile', surface: 'UI: job tiles and their stats popover (the job payload, and the audit / QoL / Impact requests)',
    feeds: ['searching/searchMain/metrics.ts', 'searching/SearchAudit.ts', 'searching/SearchQualityOfLife.ts', 'searching/SearchImpactAI.ts', 'searching/SearchCompanyAiUnified.ts'] },
  { id: 'ui.employerTile', surface: 'UI: employer tiles (the employers:search rows)',
    feeds: ['searching/searchEmployers/scoreEmployer.ts'] },
  { id: 'ui.badges', surface: 'UI: impact badges (the badge bar on each employer)',
    feeds: ['utils/EmployerBadgeEligibility.ts', 'searching/searchMain/ranking.ts', 'searching/searchEmployers/scoreEmployer.ts'] },
  { id: 'ui.categoryTiles', surface: 'UI: category tiles (which employers a category lists)',
    feeds: ['searching/EmployerImpactCategoryStore.ts'] },
  { id: 'employer.moreInfo', surface: 'employer more info: the job popover\'s employer block (no separate employer payload was found; it is the job payload)',
    feeds: ['searching/searchMain/metrics.ts'] },
  { id: 'medals.tray', surface: 'medals view: the scorecard tray (employer:scorecard: explanation and matrix)',
    feeds: ['server/iomodule/ioOnEmployerScorecard.ts'] },
]

/** The values each output path gives for one employer, by surface, computed by the server functions the surfaces use. */
export function outputPathValues(employer: ScrapedEmployer, answers: Record<string, any>, config: ScorecardConfig): Record<string, Record<string, number>> {
  const shownNow = userFacingScores(employer)
  // The employer's tray: the scorecard's own breakdown, the tile's Org Health and QoL, the category balance's last step.
  const explanations = explainScorecard(config, answers as never)
  const tile = { audit: shownNow.audit, qualityOfLife: shownNow.qualityOfLife }
  const impactAnswers = answers.impact as Record<string, unknown> | undefined
  const tray = balanced(shown(explanations, tile), impactAnswers, '')
  // The stored answer's own scores (scoreScorecard), which the category store reads from its row.
  const stored = scoreScorecard(config, answers as never)
  const job = buildJobAiPayload({ scrapedEmployer: employer } as unknown as ScrapedJob)
  const jobValues = { audit: job?.audit.score ?? 0, impact: job?.impact.score ?? 0, qualityOfLife: job?.qualityOfLife.score ?? 0 }
  const record = { name: employer.name, jobs: [], employer, locationLabel: '', locationLat: null, locationLon: null, locationIsFallback: false, employerImpactCategories: [] } as unknown as EmployerRecord
  const card = employerScores(record, null, null)
  const cardValues = { audit: card.audit * 100, impact: card.impact * 100, qualityOfLife: card.qualityOfLife * 100 }
  return {
    'medals.tray': { audit: tray.audit.final, impact: tray.impact.final, qualityOfLife: tray.qualityOfLife.final },
    'search.index': { mean: employerAiScore(employer) * 100 },
    'search.jobPayload': jobValues,
    'ui.jobTile': jobValues,
    'employer.moreInfo': jobValues,
    'search.employers': cardValues,
    'ui.employerTile': cardValues,
    'ui.badges': { verdict: getEmployerBadgeEligibility(employer).eligible ? 1 : 0 },
    'ui.categoryTiles': { verdict: clearsImpactBadgeBar(userFacingScoresOf(employer.name, employer.promptVersion,
      { audit: stored.audit, impact: stored.impact, qualityOfLife: stored.qualityOfLife })) ? 1 : 0 },
  }
}

/** What each surface should give for the same employer: the user-facing scores, and the verdicts they decide. */
export function expectedPathValues(employer: ScrapedEmployer): Record<string, Record<string, number>> {
  const shownNow = userFacingScores(employer)
  const verdict = { verdict: shownBadgeBar(shownNow) ? 1 : 0 }
  const tileVerdict = { verdict: shownTileBar(shownNow) ? 1 : 0 }
  const scores = { audit: shownNow.audit, impact: shownNow.impact, qualityOfLife: shownNow.qualityOfLife }
  return {
    'medals.tray': scores,
    'search.index': { mean: (shownNow.audit + shownNow.impact + shownNow.qualityOfLife) / 3 },
    'search.jobPayload': scores,
    'ui.jobTile': scores,
    'employer.moreInfo': scores,
    'search.employers': scores,
    'ui.employerTile': scores,
    'ui.badges': verdict,
    'ui.categoryTiles': tileVerdict,
  }
}

/** Output paths that call getEffectiveUnifiedCompanyAiScores in their own source, which must not ask for the raw scores. */
export const OUTPUT_SOURCES = [
  'searching/SearchMain.ts', 'searching/SearchUtils.ts', 'searching/searchEmployers/scoreEmployer.ts',
  'searching/searchMain/metrics.ts', 'searching/SearchCompanyAiUnified.ts', 'server/iomodule/ioOnEmployerScorecard.ts',
  'searchIndex/jobDocument.ts', 'utils/EmployerBadgeEligibility.ts',
] as const

/** The server's source root (server/src). */
const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')

/** Each source output path calls the user-facing function and never asks it for `raw`; a missing call or raw read is a failure. */
export function outputSourceProblems(read: (file: string) => string | null = (file) => {
  const full = path.join(SRC, file)
  return existsSync(full) ? readFileSync(full, 'utf8') : null
}): string[] {
  const problems: string[] = []
  for (const file of OUTPUT_SOURCES) {
    const text = read(file)
    if (text === null) {
      problems.push(`${file}: not found`)
      continue
    }
    if (!text.includes('getEffectiveUnifiedCompanyAiScores(')) problems.push(`${file}: does not read the user-facing scores (getEffectiveUnifiedCompanyAiScores)`)
    if (/getEffectiveUnifiedCompanyAiScores\([^)]*raw\s*:\s*true/.test(text)) problems.push(`${file}: reads the raw (pre-balance) scores for output`)
  }
  return problems
}

/**
 * Every server module that builds something a visitor's client receives (the static guard, 2026-10-26): none may read a raw
 * or pre-balance score. Only SearchCompanyAiUnified.ts may ask for raw scores (its own getEffectiveUnifiedCompanyAiScores).
 */
export const CLIENT_PAYLOAD_MODULES = [
  'searchIndex/jobDocument.ts', 'searchIndex/indexedJobs.ts', 'searchIndex/indexServer.ts', 'searchIndex/searchIndexRuntime.ts',
  'searching/searchMain/metrics.ts', 'searching/searchMain/ranking.ts', 'searching/searchMain/helpers.ts', 'searching/SearchMain.ts',
  'searching/SearchUtils.ts', 'searching/searchEmployers/scoreEmployer.ts', 'searching/searchEmployers/SearchEmployers.ts',
  'searching/SearchAudit.ts', 'searching/SearchQualityOfLife.ts', 'searching/SearchImpactAI.ts', 'searching/SearchImpact.ts',
  'searching/EmployerImpactCategoryStore.ts', 'utils/EmployerBadgeEligibility.ts',
  'server/iomodule/ioOnEmployerScorecard.ts', 'server/iomodule/ioOnEmployerSearch.ts', 'server/iomodule/ioOnJobGet.ts',
  'server/iomodule/emitInitialState.ts',
] as const

const RAW_READ = /\braw\s*:\s*true\b|\.(ai_impact_score|ai_score|employeeQualityOfLifeScore)\b/

/** The files a surface names must exist, and the client-payload modules must not read raw scores (comment lines aside). */
export function clientPayloadProblems(read: (file: string) => string | null = (file) => {
  const full = path.join(SRC, file)
  return existsSync(full) ? readFileSync(full, 'utf8') : null
}): string[] {
  const problems: string[] = []
  for (const file of CLIENT_PAYLOAD_MODULES) {
    const text = read(file)
    if (text === null) {
      problems.push(`${file}: not found (a client payload module)`)
      continue
    }
    text.split('\n').forEach((line, index) => {
      if (/^\s*(\/\/|\*|\/\*)/.test(line)) return
      const hit = RAW_READ.exec(line)
      if (hit) problems.push(`${file}:${index + 1}: reads a raw or pre-balance score (${hit[0]})`)
    })
  }
  for (const surface of USER_FACING_SURFACES) {
    for (const file of surface.feeds) {
      if (read(file) === null) problems.push(`surface ${surface.id}: feed ${file} not found`)
    }
  }
  return problems
}

/** Each path's values against the user-facing ones for the sampled employers (examples up to 20). */
export function pathProblems(
  samples: ReadonlyArray<{ key: string; employer: ScrapedEmployer; answers: Record<string, any> }>,
  config: ScorecardConfig,
): { compared: number; problems: string[]; byPath: Record<string, number> } {
  const problems: string[] = []
  const byPath: Record<string, number> = {}
  let compared = 0
  for (const sample of samples) {
    const actual = outputPathValues(sample.employer, sample.answers, config)
    const expected = expectedPathValues(sample.employer)
    compared += 1
    for (const [pathName, values] of Object.entries(expected)) {
      for (const [field, want] of Object.entries(values)) {
        const got = actual[pathName]?.[field]
        const isVerdict = field === 'verdict'
        const same = got !== undefined && (isVerdict ? got === want : Math.abs(got - want) <= SAME_SCORE_TOLERANCE)
        if (!same) {
          byPath[pathName] = (byPath[pathName] ?? 0) + 1
          problems.push(`${sample.key}: ${pathName}.${field} ${got === undefined ? 'missing' : got.toFixed(2)} vs user-facing ${want.toFixed(2)}`)
        }
      }
    }
  }
  return { compared, problems, byPath }
}

/** The sample: every stored scorecard's employer that the cache holds, evenly spaced in key order. */
export function sampleEmployers(stored: readonly StoredAnswer[], employerFor: (key: string) => ScrapedEmployer | null = (key) => scrapedEmployerCache.getCachedEmployerByName(key), limit = SAMPLE_EMPLOYERS) {
  const sorted = [...stored].sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
  const step = Math.max(1, Math.ceil(sorted.length / limit))
  const out: Array<{ key: string; employer: ScrapedEmployer; answers: Record<string, any> }> = []
  for (let i = 0; i < sorted.length && out.length < limit; i += step) {
    let employer: ScrapedEmployer | null = null
    try {
      employer = employerFor(sorted[i].key)
    } catch {
      employer = null   // no cache to read (a test's database): the sample simply holds fewer employers
    }
    // An employer the cache holds without AI scores has no user-facing scores to compare (a stored scorecard waits for its record).
    if (employer && employerHasAnyAiData(employer)) out.push({ key: sorted[i].key, employer, answers: sorted[i].answers as Record<string, any> })
  }
  return out
}

/** R3 on the stored scorecards: each surface's values against the user-facing scores, and the sources and static guards. */
export function userFacingPathCheck(stored: readonly StoredAnswer[], config: ScorecardConfig = loadScorecardConfig(), employerFor?: (key: string) => ScrapedEmployer | null): GuardrailCheck {
  const name = 'R3 one user-facing score'
  const samples = sampleEmployers(stored, employerFor)
  const { compared, problems, byPath } = pathProblems(samples, config)
  const sources = outputSourceProblems()
  const statics = clientPayloadProblems()
  const all = [...sources, ...statics, ...problems]
  const counts = USER_FACING_SURFACES.map((surface) => `${surface.id} ${byPath[surface.id] ?? 0}`).join(', ')
  return {
    name, ok: all.length === 0,
    summary: `${compared} employers on ${USER_FACING_SURFACES.length} surfaces, ${OUTPUT_SOURCES.length} sources and ${CLIENT_PAYLOAD_MODULES.length} client payload modules: `
      + `${all.length} differ from the user-facing scores (${counts}; sources ${sources.length}; static ${statics.length})`,
    lines: all.slice(0, EXAMPLES),
    ...(all.length ? { fix: 'every surface must show the user-facing scores (getEffectiveUnifiedCompanyAiScores, or userFacingScoresOf for a stored row); no client payload module may read a raw score; see guardrails.md, Batch 5 and the surface list' } : {}),
  }
}

// ── R4: one curve for every employer (2026-10-26) ─────────────────────────────────────────────────────────────────────────

/** The user-facing curves (display_layer.json): Org Health and QoL. Impact's category balance is a per-type step and is not checked here. */
export const CURVE_SCORES = ['audit', 'qualityOfLife'] as const
export type CurveScore = (typeof CURVE_SCORES)[number]
export type Knots = Array<[number, number]>
/** display_layer.json's keys besides the two curves: its own record. Any other key would be a curve for part of the employers. */
const CURVE_FILE_META = new Set(['weightsVersion', 'about', 'note', 'fittedOn', 'fittedAt'])
/** Code that applies a curve: no branch on an organisation's type or category (comment lines aside). */
const CURVE_BRANCH = /organi[sz]ation|typeCategories|purposeCategor|\bcategor(y|ies)\b/i
const CURVE_SOURCE_FILES = {
  displayLayer: 'searching/scorecard/DisplayLayer.ts',
  scorecard: 'searching/scorecard/CompanyScorecard.ts',
  unified: 'searching/SearchCompanyAiUnified.ts',
} as const

const readIfExists = (file: string): string | null => (existsSync(file) ? readFileSync(file, 'utf8') : null)
const codeLines = (text: string): string[] => text.split('\n').filter((line) => !/^\s*(\/\/|\*|\/\*)/.test(line))

/** A function's source, from its header to its closing brace at the start of a line (null when the header is not there). */
export function functionSource(text: string, header: string): string | null {
  const start = text.indexOf(header)
  if (start < 0) return null
  const end = text.indexOf('\n}\n', start)
  return end < 0 ? text.slice(start) : text.slice(start, end + 3)
}

/** Knots as the curve reads them: [score in, score shown] pairs with the score in strictly increasing. */
function knotProblems(label: string, value: unknown): string[] {
  if (value === undefined) return [`${label}: no curve (the knots are missing)`]
  const pairs = Array.isArray(value) && value.every((pair) => Array.isArray(pair) && pair.length === 2 && pair.every((n) => typeof n === 'number' && Number.isFinite(n)))
  if (!pairs) return [`${label}: not a list of [score in, score shown] pairs`]
  const xs = (value as number[][]).map((pair) => pair[0])
  return xs.every((x, i) => i === 0 || x > xs[i - 1]) ? [] : [`${label}: the score-in values are not strictly increasing`]
}

/**
 * R4 (a), static: the curve's parameters hold one curve per score and no entry for an organisation type or category, and
 * the code that applies them never branches on one. `dir` is the weight files' folder; the reads are injectable for tests.
 */
export function curveConfigProblems(
  dir: string = scorecardConfigDir(),
  read: (file: string) => string | null = readIfExists,
  readSource: (file: string) => string | null = (file) => readIfExists(path.join(SRC, file)),
): string[] {
  const problems: string[] = []
  const displayText = read(path.join(dir, 'display_layer.json'))
  if (displayText === null) {
    problems.push('display_layer.json: not found (the user-facing curve)')
  } else {
    let file: Record<string, unknown> = {}
    try {
      file = JSON.parse(displayText) as Record<string, unknown>
    } catch {
      problems.push('display_layer.json: not valid JSON')
    }
    for (const key of Object.keys(file)) {
      if (!CURVE_FILE_META.has(key) && !(CURVE_SCORES as readonly string[]).includes(key)) {
        problems.push(`display_layer.json: "${key}" is a curve of its own; the user-facing curve is one, for every employer`)
      }
    }
    for (const score of CURVE_SCORES) problems.push(...knotProblems(`display_layer.json ${score}`, file[score]))
  }
  const scorecardText = read(path.join(dir, 'scorecard.json'))
  if (scorecardText === null) {
    problems.push('scorecard.json: not found (the pipeline re-balance)')
  } else {
    let rebalance: Record<string, unknown> = {}
    try {
      rebalance = (JSON.parse(scorecardText) as { rebalance?: Record<string, unknown> }).rebalance ?? {}
    } catch {
      problems.push('scorecard.json: not valid JSON')
    }
    for (const key of Object.keys(rebalance)) {
      if (!(SCORE_NAMES as string[]).includes(key)) problems.push(`scorecard.json rebalance: "${key}" is a curve of its own; the curves are one per score (${SCORE_NAMES.join(', ')})`)
      else problems.push(...knotProblems(`scorecard.json rebalance ${key}`, rebalance[key]))
    }
  }
  const display = readSource(CURVE_SOURCE_FILES.displayLayer)
  if (display === null) problems.push(`${CURVE_SOURCE_FILES.displayLayer}: not found`)
  else for (const line of codeLines(display)) if (CURVE_BRANCH.test(line)) problems.push(`${CURVE_SOURCE_FILES.displayLayer}: the curve branches on a type or category: ${line.trim()}`)
  const rebalanced = readSource(CURVE_SOURCE_FILES.scorecard)
  const rebalancedBody = rebalanced === null ? null : functionSource(rebalanced, 'export function rebalanced(')
  if (rebalancedBody === null) problems.push(`${CURVE_SOURCE_FILES.scorecard}: rebalanced() not found`)
  else for (const line of codeLines(rebalancedBody)) if (CURVE_BRANCH.test(line)) problems.push(`rebalanced(): branches on a type or category: ${line.trim()}`)
  const unified = readSource(CURVE_SOURCE_FILES.unified)
  const unifiedBody = unified === null ? null : functionSource(unified, 'export function getEffectiveUnifiedCompanyAiScores(')
  if (unifiedBody === null) {
    problems.push(`${CURVE_SOURCE_FILES.unified}: getEffectiveUnifiedCompanyAiScores() not found`)
  } else {
    for (const score of CURVE_SCORES) {
      if (!unifiedBody.includes(`displayScore('${score}'`)) problems.push(`getEffectiveUnifiedCompanyAiScores(): ${score} does not go through the user-facing curve (displayScore)`)
    }
    if (unifiedBody.includes("displayScore('impact'")) problems.push('getEffectiveUnifiedCompanyAiScores(): Impact goes through the display curve (Impact has its own balance, not this curve)')
    // The category balance (balancedImpact) is the one per-type step and sits on Impact only; it is not part of this curve.
    for (const line of codeLines(unifiedBody)) if (CURVE_BRANCH.test(line)) problems.push(`getEffectiveUnifiedCompanyAiScores(): branches on a type or category: ${line.trim()}`)
  }
  return problems
}

/** The user-facing curves as display_layer.json has them, or null when either is missing (the config part then fails). */
export function readCurveKnots(dir: string = scorecardConfigDir()): Record<CurveScore, Knots> | null {
  const text = readIfExists(path.join(dir, 'display_layer.json'))
  if (text === null) return null
  try {
    const file = JSON.parse(text) as Partial<Record<CurveScore, Knots>>
    return file.audit && file.qualityOfLife ? { audit: file.audit, qualityOfLife: file.qualityOfLife } : null
  } catch {
    return null
  }
}

export interface CurveDataResult { compared: number; types: Record<string, number>; groups: number; problems: string[] }

/**
 * R4 (b), data: each employer's shown Org Health and QoL against the curve of its pre-curve score (the same employer's score
 * before the curve, from getEffectiveUnifiedCompanyAiScores raw), and employers of different types with the same pre-curve
 * score against each other. Category balance is not compared (Impact only).
 */
export function curveDataProblems(samples: ReadonlyArray<{ key: string; employer: ScrapedEmployer; answers: Record<string, any> }>, knots: Record<CurveScore, Knots>, enabled: boolean = isDisplayLayerEnabled()): CurveDataResult {
  const problems: string[] = []
  const types: Record<string, number> = {}
  const groups = new Map<string, Map<string, Set<number>>>()
  let compared = 0
  for (const sample of samples) {
    const type = typeOf(sample.answers as never)
    types[type] = (types[type] ?? 0) + 1
    const pre = getEffectiveUnifiedCompanyAiScores(sample.employer, { raw: true })
    const shown = getEffectiveUnifiedCompanyAiScores(sample.employer)
    compared += 1
    for (const score of CURVE_SCORES) {
      const before = score === 'audit' ? pre.auditScore : pre.qualityOfLifeScore
      const got = score === 'audit' ? shown.auditScore : shown.qualityOfLifeScore
      const want = enabled ? Math.round(throughKnots(before, knots[score])) : before
      if (got !== want) problems.push(`${sample.key} (${type}): ${score} shown ${got}, the curve of its pre-curve ${before.toFixed(2)} is ${want}`)
      const group = groups.get(`${score} ${before.toFixed(2)}`) ?? new Map<string, Set<number>>()
      group.set(type, (group.get(type) ?? new Set<number>()).add(got))
      groups.set(`${score} ${before.toFixed(2)}`, group)
    }
  }
  let pairs = 0
  for (const [key, byType] of groups) {
    if (byType.size < 2) continue
    pairs += 1
    const shownValues = new Set([...byType.values()].flatMap((set) => [...set]))
    if (shownValues.size > 1) problems.push(`${key}: employers of ${byType.size} types with the same pre-curve score show ${[...shownValues].join(', ')}`)
  }
  return { compared, types, groups: pairs, problems }
}

/** The sample for R4: sampleEmployers, plus one employer of each organisation type the sample misses (the first in key order). */
function curveSample(stored: readonly StoredAnswer[], employerFor?: (key: string) => ScrapedEmployer | null) {
  const lookup = employerFor ?? ((key: string) => scrapedEmployerCache.getCachedEmployerByName(key))
  const samples = sampleEmployers(stored, employerFor)
  const seen = new Set(samples.map((sample) => typeOf(sample.answers as never)))
  const declared = Object.keys(getTypeQuestions()?.types ?? {})
  const missing = new Set(declared.filter((type) => !seen.has(type)))
  for (const row of [...stored].sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))) {
    if (missing.size === 0) break
    const type = typeOf(row.answers as never)
    if (!missing.has(type)) continue
    let employer: ScrapedEmployer | null = null
    try {
      employer = lookup(row.key)
    } catch {
      employer = null
    }
    if (employer && employerHasAnyAiData(employer)) {
      samples.push({ key: row.key, employer, answers: row.answers as Record<string, any> })
      missing.delete(type)
    }
  }
  return { samples, declared: declared.length, uncovered: [...missing] }
}

/** R4: the configuration (a) and the sampled data (b) with one shared curve. */
export function curveCheck(stored: readonly StoredAnswer[], options: { dir?: string; employerFor?: (key: string) => ScrapedEmployer | null } = {}): GuardrailCheck {
  const name = 'R4 one curve for every employer'
  const dir = options.dir ?? scorecardConfigDir()
  const config = curveConfigProblems(dir)
  const knots = readCurveKnots(dir)
  const { samples, declared, uncovered } = curveSample(stored, options.employerFor)
  const data = knots ? curveDataProblems(samples, knots) : { compared: 0, types: {}, groups: 0, problems: [] as string[] }
  const all = [...config, ...data.problems]
  const typesSeen = Object.keys(data.types).length
  return {
    name, ok: all.length === 0,
    summary: `curve: ${config.length} config problems (display_layer.json, scorecard.json rebalance, the code); ${data.compared} employers of ${typesSeen} `
      + `organisation types re-curved (${declared - uncovered.length} of ${declared} declared types in the sample), ${data.groups} same-score pairs across types; ${data.problems.length} differ`,
    lines: all.slice(0, EXAMPLES),
    ...(all.length ? { fix: 'one curve for every employer: display_layer.json and scorecard.json rebalance hold one curve per score (audit, qualityOfLife, impact), with no organisation type or category in them or in the code that applies them (python/experiments/tools/fit_display_layer.py; python/rebalance.py)' } : {}),
  }
}

/** All the re-balance asserts, for DevGuardrails.ts. */
export function rebalanceChecks(stored: readonly StoredAnswer[], config?: ScorecardConfig, options: RebalanceOptions & { employerFor?: (key: string) => ScrapedEmployer | null } = {}): GuardrailCheck[] {
  // R4 (2026-10-26): one curve for every employer, whatever its type (the configuration and the sampled data).
  return [medalRebalanceCheck(options), userFacingRebalanceCheck(options), userFacingPathCheck(stored, config, options.employerFor),
    curveCheck(stored, { dir: options.dir, employerFor: options.employerFor })]
}

export interface RebalanceRefusal { exit?: (code: number) => never | void; production?: boolean; dir?: string; version?: CurrentVersions | null }

/** The release server does not launch without R1 and R2 (the config parts; R3 reads the stored data and is a dev check). */
export function refuseLaunchOnRebalance(options: RebalanceRefusal = {}): GuardrailCheck[] | null {
  if (!(options.production ?? isProduction())) return null
  const exit = options.exit ?? ((code: number) => process.exit(code))
  const statics = [...outputSourceProblems(), ...clientPayloadProblems()]
  const curveProblems = curveConfigProblems(options.dir ?? scorecardConfigDir())
  const checks = [medalRebalanceCheck(options), userFacingRebalanceCheck(options), {
    name: 'R3 static: user-facing surfaces', ok: statics.length === 0,
    summary: `${OUTPUT_SOURCES.length} sources and ${CLIENT_PAYLOAD_MODULES.length} client payload modules read the user-facing scores`,
    lines: statics.slice(0, EXAMPLES), ...(statics.length ? { fix: 'no client payload may read a raw score; see guardrails.md, Batch 5' } : {}),
  }, {
    // R4 (a): the curve's configuration and code hold no entry for an organisation type or category (2026-10-26).
    name: 'R4 static: one curve', ok: curveProblems.length === 0,
    summary: 'the user-facing curve (display_layer.json, scorecard.json rebalance, the code that applies them) has no per-type or per-category entry',
    lines: curveProblems.slice(0, EXAMPLES), ...(curveProblems.length ? { fix: 'one curve for every employer; see guardrails.md, Batch 5 (R4)' } : {}),
  }]
  const failed = checks.filter((check) => !check.ok)
  if (failed.length === 0) {
    console.log(`[Guardrails] release gate: the medal re-balance and the user-facing re-balance are on record (${checks.map((c) => c.summary).join('; ')}).`)
    return checks
  }
  for (const check of failed) {
    console.error(`[Guardrails] FAIL ${check.name}: ${check.summary}`)
    for (const line of check.lines) console.error(`    ${line}`)
    if (check.fix) console.error(`    to fix: ${check.fix}`)
  }
  console.error('[Guardrails] The release server does not launch (the owner, 2026-10-26: a medal re-balance on an aligned pool, then the user-facing one; guardrails.md, Batch 5).')
  exit(1)
  return checks
}
