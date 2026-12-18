import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { BASE_MULTIPLIERS } from '../../shared/scoreMultipliers.js'
import { itemMeta, NARROW_KINDS, ownSite, REVIEW_HOST, type ItemMeta } from './EvidenceMeta.js'
import { countedLevels, harmfulLevel, medalImpact, medalQuestion, medalShares, sidePoints, type MedalLevel, type MedalsConfig } from './MedalScorecard.js'
import { bandedRating, levelFact, numberFact, numberSourceOf } from './NumberFacts.js'
import { orderedRows } from './MedalOrder.js'
import { careCell, destackGroups, whenFields, getTypeQuestions, INTERACTING_FIELDS, questionLow, typeRows, isStaffing, layeredScores, layerQuestions, layerValue, lowestPoints, NOT_ASKED, overallPoints, setTypeQuestions, shareMedal, staffingOnlyRow, tablePoints, typeOf, type LayerRow, type ScoreLayer, type TypeQuestions, layerAffine } from './ScoreLayer.js'

// The employer scorecard behind company-AI prompt 8.0: the model answers fixed multiple-choice questions (with a
// cited evidence number for claims about the employer's own record), and this code turns the answers into the audit,
// impact and quality-of-life scores. The questions, citation rules, penalties and fitted points come from
// prompts/company_ai_v8/scorecard.json, exported by python/export_scorecard.py from python/scorecard.py (the one
// definition; this file ports its gate(), normalize(), features(), score() and penalized(), and the parity test checks
// the port against Python's scores for golden answers). See python/experiments/2026-09-30_*.ipynb for how it was chosen.

export type ScoreName = 'audit' | 'qualityOfLife' | 'impact'
export const SCORE_NAMES: ScoreName[] = ['audit', 'qualityOfLife', 'impact']

interface Level { name: string; goodness: number | null; cite: boolean }
/**
 * kind: `ordinal` (fitted points by goodness), `category` (fitted points per level), `medal` (scorecard v11: points by its
 * medal, from the config's `medals`, not fitted) or `context` (v11: asked and stored for the rules that hide an employer,
 * never scored or shown as a medal).
 */
interface Question { key: string; kind: 'ordinal' | 'category' | 'medal' | 'context'; unknown: boolean; fallback: string; levels: Level[] }

/** Not a fitted question: scored by its medal (v11), or not scored at all. */
const unfitted = (question: Question) => question.kind === 'medal' || question.kind === 'context'
type Condition = Record<string, string[]>

export interface ScorecardConfig {
  promptVersion: string
  scorecardVersion: string
  model: string
  unknown: string
  sourceSuffix: string
  questions: Record<ScoreName, Question[]>
  shared: Partial<Record<ScoreName, Array<{ owner: ScoreName; key: string }>>>
  numbers: Partial<Record<ScoreName, Array<{ key: string; scale: number }>>>
  numberSource: Partial<Record<ScoreName, string>>
  lists: Partial<Record<ScoreName, Array<{ key: string; items: string[]; sign: number }>>>
  tags: string[]
  legalReset: Record<string, string>
  uncitedLegalKey: string
  sentimentBands: Array<{ atLeast: number; level: string }>
  reviewRating: string
  /** sizeTempered: a red flag made only of exposure answers, which takes t of its share for a big employer (sizeTemper). */
  /** cluster 'legal': a red flag of the legal record (legalCluster), of which only the largest takes its share. */
  /** gravityScaled: a red flag made only of the most serious legal matter's answers, which takes the seriousness factor of its share (gravity). */
  penalties: Array<{ score: ScoreName; when: Condition; take: number; label: string; sizeTempered?: boolean; gravityScaled?: boolean; cluster?: 'legal' }>
  /**
   * One legal record (scorecard.LEGAL_CLUSTER): of these questions' shortfalls (fitted points below each one's best
   * answer), the largest counts in full and the others alpha of theirs.
   */
  legalCluster?: { questions: string[]; alpha: number; by_source?: boolean; describes?: Record<string, string>; distinct_when?: Record<string, string[]> }
  /** An industry with recognised harms (scorecard.HARMFUL_INDUSTRY): these impact answers when impact_area is harmful_industry. */
  harmfulIndustry?: Record<string, string>
  floors: Array<{ score: ScoreName; when: Condition; floor: number }>
  lift: Partial<Record<ScoreName, number>>
  neutral: Partial<Record<ScoreName, number>>
  trustAt: Partial<Record<ScoreName, number>>
  limitedBelow: number
  maxTake: number
  scoreFloor: number
  /** Soft ceiling: lifted scores above this bend toward 100 (softCeiling). */
  ceilingKnee: number
  /**
   * 8.27.0: each score's highest lifted value (its best answers, scorecard.best_points), where the bend reaches 100; and
   * the range every score ends in, [10, 100] (the owner's call: "all 3 score categories should range from 10-100").
   * Missing: the old bend toward a 100 never reached, and no range.
   */
  ceilingTop?: Partial<Record<ScoreName, number>>
  scoreRange?: [number, number]
  /** v10 (2026-10-06, the owner's ask): a monotone remap of each score, applied last: [x, y] knots, straight lines between. */
  rebalance?: Partial<Record<ScoreName, Array<[number, number]>>>
  /**
   * Scorecard v11 (python/scorecard_v11.py): Impact scored by its medals (base + medal points - harms, MedalScorecard.ts),
   * not fitted; Org Health's and Quality of Life's medal questions add their points to their fitted scores. Missing: v10.
   */
  medals?: MedalsConfig
  /**
   * The audit weighed for size: by its answer to `question`, a big employer's exposure answers (lawsuits, enforcement,
   * complaints, press: `tempered`) count t of their shortfall, and its sizeTempered red flags take t of their share.
   * `temperedWith`: answers tempered only alongside another (the legal issue's status and recency go with its severity).
   */
  sizeTemper?: {
    question: string; t: Record<string, number>; tempered: Record<string, string[]>; temperedWith: Record<string, string>
    /** 9.13.0: 'ordinary': a finding counts t of its shortfall from the ordinary answer (missing: from the best). */
    anchor?: 'ordinary'
  }
  /**
   * 9.13.0 (the owner's goal, 2026-10-09: score as close as possible to the vibe grades, on evidence): parts of the config
   * an employer of a given size is scored with instead (by its answer to sizeTemper.question; configFor), each replacing
   * the top-level part of the same name: a big employer's red flags, fitted weights, seriousness factors and Impact's
   * deductions read for the exposure its size brings (python/scorecard_v11.SIZE_READING).
   */
  bySize?: Record<string, Partial<Omit<ScorecardConfig, 'bySize'>>>
  /** 9.14.0: the site's "for good" categories (EmployerImpactCategory labels) by the main call's organisation type. */
  typeCategories?: Record<string, string[]>
  /**
   * How serious the most serious legal matter is (scorecard.GRAVITY): by the audit answer to `question` (given by the claim
   * check, not asked in the prompt), the answers in `scales` count `factors[level]` of their shortfall and the gravityScaled
   * red flags take it of their share, labelled with flagWords. Other levels, and no answer, count in full.
   */
  gravity?: { question: string; levels: string[]; factors: Record<string, number>; scales: string[]; flagWords: Record<string, string>; asked?: boolean }
  /** v6: questions code answers from our own data (python/own_data.py), not asked in the prompt. */
  codeAnswered?: string[]
  /**
   * v6: review pages weighed by what they are and how many reviews they cover (python/evidence_meta.py). A narrow page
   * (one review; filtered by a word, a job title or a place) counts as no source; each quality-of-life answer cited to
   * an employee review page counts n / (n + prior_reviews) of its difference from the ordinary answer; a page stating no
   * count (and none on its site) stands on assumed_reviews.
   */
  reviewEvidence?: { narrow_kinds: string[]; prior: number; prior_reviews: number; assumed_reviews: number }
  /** v6: a mission claim whose every citation is the employer's own description falls back to no mission (unless registered or public). */
  missionSources?: { areas: string[]; fallback: string }
  /** v6: a staffing agency's or job board's impact answers (no social mission of its own). */
  agency?: Record<string, string>
  /** v6: job freedom read from the two questions it replaced: each answer's step from the ordinary one. */
  jobFreedomFrom?: Record<string, Record<string, number>>
  /**
   * v7: questions merged into one, read from the answers they replaced for answers given before (scorecard.FOLDS): each
   * answer's step from the ordinary one; the steps' mean rounded down, or the worst step when one is below 0, and the
   * first level whose bound it reaches.
   */
  folds?: Record<string, { from: Record<string, Record<string, number>>; levels: Array<[number, string]> }>
  /** v7: answers moved into the review themes: {old question: {level: [list, item]}} (scorecard.TO_THEMES). */
  toThemes?: Record<string, Record<string, [string, string]>>
  /**
   * v7: review levels set from the sub-ratings the answer took from an employee review page (scorecard.REVIEW_BANDS):
   * [question, ratings averaged, [at least, level] bands, levels kept whatever the rating, levels kept in the top band].
   */
  reviewBands?: Array<[string, string[], Array<[number, string]>, string[], string[]]>
  /** scorecard.UNRATED_CAPS: review levels above the ordinary one that need a sub-rating behind them. */
  unratedCaps?: Record<string, { above: string[]; to: string }>
  /** scorecard.IMPLIED_LEVELS: a level one answer implies of another (v7: profit-heavy or exploitative makes harm at least minor). */
  impliedLevels?: Array<{ score: string; when: [string, string[]]; key: string; from: string[]; to: string; keep_source?: boolean }>
  /** v7: complaint and praise themes count only from an employee review page, or a class or collective action by its workers. */
  themesFromReviews?: boolean
  /** v6: levels renamed since: {question: {old name: new name}}, applied to answers given before. */
  levelRenames?: Record<string, Record<string, string>>
  /** The questions and answers in words (python/export_scorecard.labels), for the scorecard breakdown in the UI. */
  labels?: ScorecardLabels
  /** Each question's words as the model was asked it (its ask, its levels' definitions): for matching cited passages. */
  citationCues?: Record<string, { ask: string; levels: Record<string, string> }>
  /** The practice employers' average features per score: what the breakdown measured answers against before reference. */
  featureMeans?: Partial<Record<ScoreName, number[]>>
  /**
   * Scorecard v5: each question's ordinary answer and the ordinary numbers. A not-found answer counts as the ordinary one,
   * and the breakdown measures every answer against the ordinary employer (whose answers are all worth 0).
   */
  reference?: { questions: Record<string, string>; numbers: Record<string, number> }
  /** For a question the model can't cite (no source field fits Gemini's schema): the questions whose citation also covers it, in order. */
  relatedSources?: Record<string, string[]>
  /** Questions whose goodness is multiplied by another's (v5: a mission's reach, immediacy... by mission centrality). */
  scaledBy?: Record<string, string>
  /** Earlier scorecard versions whose stored answers this one scores as they are (v5 reads v4's). */
  reads?: string[]
  /** v5: serious findings take their share of the score above scoreFloor (before, the score was mapped onto scoreFloor-100). */
  findingsAboveFloor?: boolean
  /** Time-bound questions (years): a cited answer whose source is dated before the window isn't counted. */
  dateWindows?: Record<string, number>
  /**
   * What the research checked for each question: the evidence sections (web-search topics and public records, by their
   * titles in the prompt) and what each searched, and the answers that mean nothing was found.
   */
  checks?: { sections: Record<string, { title: string; label: string }>; questions: Record<string, string[]>; nothingFound: Record<string, string[]> }
  points: Record<ScoreName, { intercept: number; features: string[]; weights: number[] }>
  stretch: Record<ScoreName, { fittedMean: number; factor: number; targetMean: number }>
  /**
   * 9.18.0: the scores fitted to the readers' grades (ScoreLayer.ts), from prompts/company_ai_v8/layer.json beside this file
   * (python/experiments/tools/vibe_server.py). Only the current scorecard has one; earlier versions' frozen configs don't.
   */
  layer?: ScoreLayer
  // 9.20.0-9.100.x kept separate layers for hand answers (layer_hand.json) and the scoring workers' (layer_worker.json),
  // chosen by who wrote the answer. 9.101.0 (the owner, 2026-10-22: "all employers in the same category get the same set
  // of medals applied to them"): one layer, fitted on every graded hand answer, scores every answer (configFor).
}

/** A scorecard answer: {audit: {...}, qualityOfLife: {...}, impact: {...}, tags: [...], other_tags: [...]}. */
export type ScorecardAnswers = Record<string, any>

export interface ScorecardScores {
  audit: number
  impact: number
  qualityOfLife: number
  /** Too little of the scorecard was answered to trust the score: shown as "limited information". */
  auditLimited: boolean
  qualityOfLifeLimited: boolean
  /** The red flags that brought scores down (labels, in the scorecard's order). */
  penalties: string[]
  /** How much of the audit the red flags took, 0-100 (the old "red flag score" field). */
  auditPenaltyShare: number
  /**
   * 9.18.0 (config.layer): the overall, the three scores' weighted mean with the type's and the care cell's points, which
   * the live site's floor reads; and the scorecard's own three scores before the layer (`base`), which the tray explains.
   */
  overall?: number
  base?: Record<ScoreName, number>
}

export interface EvidenceSource extends Partial<Omit<ItemMeta, 'date'>> {
  n: number; domain: string; date: string; title: string; url: string
  /** The date the page text itself states, when it adds to the search date (SourceDates.presentSourceDates); the popover shows both. */
  textDate?: string
  /** The search date is a year with no month (YYYY-01-01): shown as the year alone. */
  dateYearOnly?: boolean
  /** The search result's text, cut short for the citations drawer (withExcerpts; saved with the scorecard since 2026-10-05). */
  excerpt?: string
  /** The title of the evidence section it came from (a web-search topic, the public records, our pay data). */
  section?: string
}

/** Who the employer is, for the gate's v6 rules: a staffing agency or job board (scorecard AGENCY). */
export interface GateContext { agency?: boolean }

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const CONFIG_DIRS = [
  path.resolve(moduleDir, '../../../prompts/company_ai_v8'),
  path.resolve(moduleDir, '../../prompts/company_ai_v8'),
]

export function scorecardConfigDir(): string {
  const found = CONFIG_DIRS.find((dir) => existsSync(path.join(dir, 'scorecard.json')))
  if (!found) {
    throw new Error(`Scorecard files not found (run python/export_scorecard.py). Checked: ${CONFIG_DIRS.join(', ')}`)
  }
  return found
}

let cached: ScorecardConfig | null = null

export function loadScorecardConfig(): ScorecardConfig {
  if (!cached) {
    const config = JSON.parse(readFileSync(path.join(scorecardConfigDir(), 'scorecard.json'), 'utf8')) as ScorecardConfig
    // 9.18.0: the layer fitted to the readers' grades (SCORECARD_LAYER=off leaves it out, to compare).
    const layerFile = path.join(scorecardConfigDir(), 'layer.json')
    if (existsSync(layerFile) && process.env.SCORECARD_LAYER !== 'off') config.layer = JSON.parse(readFileSync(layerFile, 'utf8')) as ScoreLayer
    // 9.101.0: the questions asked of each organisation type (ScoreLayer.askedOfType) and the types' names for the tray.
    const typeFile = path.join(scorecardConfigDir(), 'type_questions.json')
    if (existsSync(typeFile)) setTypeQuestions(JSON.parse(readFileSync(typeFile, 'utf8')) as TypeQuestions)
    for (const score of SCORE_NAMES) {
      // Scorecard v11: Impact is scored by its medals (MedalScorecard.ts) and has no fitted points to match.
      if (score === 'impact' && config.medals) continue
      const names = featureNames(config, score)
      const pointsBySize: Array<[string, ScorecardConfig['points'] | undefined]> = [['', config.points], ...Object.entries(config.bySize ?? {}).map(
        ([size, part]): [string, ScorecardConfig['points'] | undefined] => [size, part.points])]
      for (const [size, points] of pointsBySize) {
        const expected = points?.[score]?.features
        if (!expected) continue
        if (names.length !== expected.length || names.some((name, i) => name !== expected[i])) {
          throw new Error(`Scorecard ${score} features${size ? ` (${size})` : ''} don't match the exported points (re-run python/export_scorecard.py)`)
        }
      }
    }
    applyTrayWording(config)
    cached = config
  }
  return cached
}

// medals: a level's medal fixed in the tray where its share of the question's best would understate it (9.75.0: product_purpose's
// Titanium level, above a question whose best had shown Gold).
type QuestionWording = { label?: string; ask?: string; names?: Record<string, string>; details?: Record<string, string>; medals?: Record<string, number> }

/**
 * The tray's own wording (prompts/company_ai_v8/tray_wording.json) laid over the scorecard's and each layer's labels
 * (2026-10-18, the owner: "All negative / accusitory language needs to be rewritten into the 'no x found format' and vague
 * descriptions need rich sub text"). Refits rewrite the layer files with their old labels; this file is never refitted.
 * Words only: nothing that scores reads labels.
 */
export function applyTrayWording(config: ScorecardConfig, file = path.join(scorecardConfigDir(), 'tray_wording.json')): void {
  if (!existsSync(file)) return
  const wording = (JSON.parse(readFileSync(file, 'utf8')) as { questions?: Record<string, QuestionWording> }).questions ?? {}
  const lay = (target: Record<string, QuestionWording> | undefined, key: string, over: QuestionWording) => {
    const own = target?.[key]
    if (!target || !own) return
    target[key] = {
      ...own,
      ...(over.label ? { label: over.label } : {}),
      ...(over.ask ? { ask: over.ask } : {}),
      ...(over.names ? { names: { ...(own.names ?? {}), ...over.names } } : {}),
      ...(over.details ? { details: { ...(own.details ?? {}), ...over.details } } : {}),
      ...(over.medals ? { medals: { ...(own.medals ?? {}), ...over.medals } } : {}),
    }
  }
  const labelSets = [config.labels?.questions, config.layer?.labels?.questions] as Array<Record<string, QuestionWording> | undefined>
  for (const [key, over] of Object.entries(wording)) for (const set of labelSets) lay(set, key, over)
}

/**
 * Each score's built-in multiplier for the sliders (the owner, 2026-12-12): impact, quality of life and org health all x1, from the one
 * shared file (server/src/shared/scoreMultipliers.ts). Until 2026-12-12 these were the layer's weights scaled to average 1 (9.18.0).
 */
export function scoreWeightFactors(): Record<ScoreName, number> {
  // The owner, 2026-12-12: the per-score factors fitted to the retired medal layer (org 1.30x, impact 1.17x, quality of life 0.52x)
  // made the weights uneven; every score's built-in base now comes from the one shared file the client reads too
  // (server/src/shared/scoreMultipliers.ts): impact x1, quality of life x1, org health x1.
  return { audit: BASE_MULTIPLIERS.audit, qualityOfLife: BASE_MULTIPLIERS.qualityOfLife, impact: BASE_MULTIPLIERS.impact }
}

/**
 * The config an employer is scored with (9.13.0): the employer's size's parts (config.bySize, by its answer to
 * sizeTemper.question) in place of the shared ones; the config itself when its size has none.
 */
export function configFor(given: ScorecardConfig, answers: ScorecardAnswers | null | undefined): ScorecardConfig {
  // 9.101.0, one scoring per category (the owner, 2026-10-22: "all employers in the same category get the same set of medals
  // applied to them ... Consistent & fair evaluations need to be one of the pillars of the system"): every answer is scored
  // with the one layer, whoever wrote it. answers.audit.answered_by / scored_by are provenance only (ScoredWith.ts), never
  // read here (until 9.100.x a hand answer took layer_hand.json and a worker's layer_worker.json).
  const config = given
  if (!config.bySize) return config
  const size = String(answers?.audit?.[config.sizeTemper?.question ?? 'organisation_size'] ?? '')
  const parts = config.bySize[size]
  return parts ? { ...config, ...parts, bySize: undefined } : { ...config, bySize: undefined }
}

// ── Citations ─────────────────────────────────────────────────────────────────────────────────────
const EVIDENCE_LINE = /^\[(\d+)\]\s+(\S+?)(?:,\s*(\d{4}-\d{2}-\d{2}))?:\s*(.*?)(?:\s+<(https?:\/\/[^>\s]+)>)?$/

/**
 * The numbered search results in a prompt's evidence section (what an answer's [n] can point to), each with what the v6
 * rules read (EvidenceMeta.ts): its kind of review page and review count, whether it's the employer's own description, a
 * public body's site or a register's record, and a date from its text when it states none.
 */
export function evidenceSources(prompt: string, today: Date = new Date()): EvidenceSource[] {
  const start = prompt.indexOf('## Research evidence')
  if (start === -1) {
    return []
  }
  const { company, domain: ownDomain } = ownSite(prompt)
  const sources: EvidenceSource[] = []
  for (const line of prompt.slice(start).split('\n')) {
    const match = EVIDENCE_LINE.exec(line)
    if (match) {
      const [title] = match[4].split(' — ')
      const meta = itemMeta(match[2], match[3] ?? '', match[4], match[5] ?? '', company, ownDomain, today)
      sources.push({ ...meta, n: Number(match[1]), domain: match[2], date: meta.date, title: title.trim(), url: match[5] ?? '' })
    }
  }
  return sources
}

/**
 * How much of a source's text the citations drawer shows: a search engine's short excerpt, linking to the page (the owner's
 * call, 2026-10-05; ScrapingPolicy.md "Snippets"). Summaries still never quote a source.
 */
export const EXCERPT_CHARS = 500   // 300 until the owner asked for citations "moderately" longer (2026-10-05)

/** A text cut to `limit` characters at a word, with an ellipsis when cut. */
export function excerptOf(text: string, limit = EXCERPT_CHARS): string {
  const plain = text.replace(/\s+/g, ' ').trim()
  if (plain.length <= limit) return plain
  const cut = plain.slice(0, limit)
  const space = cut.lastIndexOf(' ')
  return `${(space > limit * 0.6 ? cut.slice(0, space) : cut).replace(/[\s,;:.\u2014-]+$/, '')}\u2026`
}

/** The sources with each one's evidence section and a short excerpt of its search result's text (what the drawer shows). */
export function withExcerpts(sources: EvidenceSource[], prompt: string): EvidenceSource[] {
  const start = prompt.indexOf('## Research evidence')
  if (start === -1) return sources
  const found = new Map<number, { excerpt: string; section: string }>()
  let section = ''
  for (const line of prompt.slice(start).split('\n')) {
    const heading = /^###\s+(.*?)\s*$/.exec(line)
    if (heading) {
      section = heading[1]
      continue
    }
    const match = EVIDENCE_LINE.exec(line)
    if (match) {
      const at = match[4].indexOf(' \u2014 ')
      found.set(Number(match[1]), { excerpt: excerptOf(at === -1 ? match[4] : match[4].slice(at + 3)), section })
    }
  }
  return sources.map((source) => ({ ...source, ...(found.get(source.n) ?? {}) }))
}

/**
 * How much of the item a legal answer cites the live site's hide rule reads (9.2.4, python/live_site.LEGAL_TEXT_CHARS): a
 * court's final approval or a complaint's caption often names the settlement, the wage claims or the class after the
 * drawer's 500 characters (Graybar's, The Judge Group's). Kept beside the scorecard for RedFlagHiding.ts, never served.
 */
export const LEGAL_TEXT_CHARS = 2000

/** The text (after its title) of the evidence item the legal answer cites, its first LEGAL_TEXT_CHARS, or undefined. */
export function legalTextOf(answers: ScorecardAnswers | null | undefined, prompt: string): { n: number; text: string } | undefined {
  const cited = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit?.legal_severity_source
  const start = prompt.indexOf('## Research evidence')
  if (typeof cited !== 'number' || start === -1) return undefined
  for (const line of prompt.slice(start).split('\n')) {
    const match = EVIDENCE_LINE.exec(line)
    if (match && Number(match[1]) === cited) {
      const at = match[4].indexOf(' — ')
      return { n: cited, text: (at === -1 ? match[4] : match[4].slice(at + 3)).replace(/\s+/g, ' ').trim().slice(0, LEGAL_TEXT_CHARS) }
    }
  }
  return undefined
}

/**
 * How many results each evidence section of a prompt holds (by section title): the web-search topics' numbered results
 * and the public records' lines. A section saying it found nothing counts 0.
 */
export function researchChecks(prompt: string): Record<string, number> {
  const start = prompt.indexOf('## Research evidence')
  const counts: Record<string, number> = {}
  if (start === -1) return counts
  let section = ''
  for (const line of prompt.slice(start).split('\n')) {
    const heading = /^###\s+(.*?)\s*$/.exec(line)
    if (heading) {
      section = heading[1]
      counts[section] = 0
    } else if (/^##\s/.test(line) && section) {
      section = ''
    } else if (section && (/^\[\d+\]\s/.test(line) || /^-\s/.test(line))) {
      counts[section] += 1
    }
  }
  return counts
}

/** A score after its serious findings take `take` of it: of the part above the floor (v5), or the older mapping onto it. */
function withFindings(config: ScorecardConfig, value: number, take: number): number {
  if (config.findingsAboveFloor) {
    return value > config.scoreFloor ? config.scoreFloor + (value - config.scoreFloor) * (1 - take) : value
  }
  return config.scoreFloor + value * (1 - take) * (100 - config.scoreFloor) / 100
}

const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g

/** A summary with citation markers pointing at no evidence item removed (so every hover finds a source). */
export function cleanCitations(text: string, evidenceCount: number): string {
  const kept = String(text ?? '').replace(CITATION, (_, group: string) => {
    const numbers = group.split(',').map((n) => Number(n.trim())).filter((n) => n >= 1 && n <= evidenceCount)
    return numbers.length > 0 ? `[${numbers.join(', ')}]` : ''
  })
  return kept.replace(/\s*\[\s*\]/g, '').split(' .').join('.')
}

// ── Answers ───────────────────────────────────────────────────────────────────────────────────────
function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function levelOf(question: Question, answer: unknown): Level | undefined {
  return question.levels.find((level) => level.name === answer)
}

/** scorecard.review_weight: how much a review-based answer counts for the reviews behind it, n / (n + k). */
function reviewWeight(config: ScorecardConfig, count: number): number {
  return count / (count + config.reviewEvidence!.prior_reviews)
}

/** scorecard.answer_review_weight: a quality-of-life answer's weight from its source's review count (the numbers share theirs), else 1. */
function answerReviewWeight(config: ScorecardConfig, qol: Record<string, any>, key: string): number {
  const counts = config.reviewEvidence ? qol?.review_counts : undefined
  if (!counts || typeof counts !== 'object' || Array.isArray(counts)) return 1
  const numbers = new Set((config.numbers.qualityOfLife ?? []).map((number) => number.key))
  const source = numbers.has(key) ? numberSourceOf(config, 'qualityOfLife', qol, key) : qol[`${key}${config.sourceSuffix}`]
  const count = counts[String(source)]
  return isNumber(count) ? reviewWeight(config, count) : 1
}

/** scorecard.item_review_weight: a list item's weight from its source's review count, else 1. */
function itemReviewWeight(config: ScorecardConfig, qol: Record<string, any>, source: unknown): number {
  const counts = config.reviewEvidence ? qol?.review_counts : undefined
  const count = counts && typeof counts === 'object' ? counts[String(source)] : undefined
  return isNumber(count) ? reviewWeight(config, count) : 1
}

/** scorecard.weighted_rating: the review rating weighed for its reviews (toward the ordinary rating), or as given. */
function weightedRating(config: ScorecardConfig, qol: Record<string, any>): unknown {
  const rating = qol[config.reviewRating]
  if (!(config.reviewEvidence && isNumber(rating))) return rating
  const w = answerReviewWeight(config, qol, config.reviewRating)
  return config.reviewEvidence.prior + w * (rating - config.reviewEvidence.prior)
}

const own = (record: object, key: string) => Object.prototype.hasOwnProperty.call(record, key)

/** scorecard.derive_job_freedom: job freedom from the two questions it replaced, for answers given before it. */
function deriveJobFreedom(config: ScorecardConfig, qol: Record<string, any>): Record<string, any> {
  const from = config.jobFreedomFrom
  if (!from || !config.questions.qualityOfLife.some((question) => question.key === 'job_freedom')
    || (qol.job_freedom !== undefined && qol.job_freedom !== null && qol.job_freedom !== '')) return qol
  const steps: Array<[number, unknown]> = []
  for (const key of Object.keys(from)) {
    if (typeof qol[key] === 'string' && own(from[key], qol[key])) steps.push([from[key][qol[key]], qol[`${key}${config.sourceSuffix}`]])
  }
  if (steps.length === 0) return qol
  const total = steps.reduce((sum, [step]) => sum + step, 0)
  const level = total >= 2 ? 'very_high' : total === 1 ? 'high' : total === 0 ? 'some' : 'low'
  const out: Record<string, any> = { ...qol, job_freedom: level }
  if (total !== 0) {
    let lead: [number, unknown] | undefined
    for (const pair of steps) if (pair[0] * total > 0 && (!lead || Math.abs(pair[0]) > Math.abs(lead[0]))) lead = pair
    out[`job_freedom${config.sourceSuffix}`] = lead![1]
  }
  return out
}

/** scorecard.derive_folds: v7's merged questions (folds) and answers moved into the themes (toThemes), for answers given before. */
function deriveFolds(config: ScorecardConfig, qol: Record<string, any>): Record<string, any> {
  if (!config.folds && !config.toThemes) return qol
  const keys = new Set(config.questions.qualityOfLife.map((question) => question.key))
  const suffix = config.sourceSuffix
  let out = qol
  for (const [key, fold] of Object.entries(config.folds ?? {})) {
    if (!keys.has(key) || (out[key] !== undefined && out[key] !== null && out[key] !== '')) continue
    const steps: Array<[number, unknown]> = []
    for (const old of Object.keys(fold.from)) {
      if (typeof out[old] === 'string' && own(fold.from[old], out[old])) steps.push([fold.from[old][out[old]], out[`${old}${suffix}`]])
    }
    if (steps.length === 0) continue
    const values = steps.map(([step]) => step)
    const worst = Math.min(...values)
    const combined = worst < 0 ? worst : Math.floor(values.reduce((sum, value) => sum + value, 0) / values.length)
    out = { ...out, [key]: fold.levels.find(([bound]) => combined >= bound)![1] }
    const present = (n: unknown) => n !== undefined && n !== null
    const source = steps.find(([step, n]) => step === combined && present(n))?.[1] ?? steps.find(([, n]) => present(n))?.[1]
    if (present(source)) out[`${key}${suffix}`] = source
  }
  for (const [old, moves] of Object.entries(config.toThemes ?? {})) {
    if (keys.has(old) || typeof out[old] !== 'string' || !own(moves, out[old])) continue
    const [listKey, item] = moves[out[old]]
    const listed = (Array.isArray(out[listKey]) ? out[listKey] : []).filter((entry: unknown) => entry && typeof entry === 'object')
    if (!listed.some((entry: any) => entry.item === item)) out = { ...out, [listKey]: [...listed, { item, source: out[`${old}${suffix}`] }] }
  }
  return out
}

/**
 * 9.94.0 (scorecard.FINDING_FLOORS; scoringGuide 10.41): a treatment level cited to another item than the review page (a
 * settled or upheld discrimination, harassment or retaliation matter brought by staff) is a floor: the worse of it and the
 * ratings' band stands, so a finding always costs points.
 */
export const FINDING_FLOORS: Record<string, readonly string[]> = {
  treatment: ['very_respectful', 'respectful', 'mixed', 'poor', 'hostile', 'harassment_or_discrimination'],
}

function findingFloor(key: string, given: unknown, level: string, givenSource: unknown, page: unknown): boolean {
  const order = FINDING_FLOORS[key]
  if (!order || typeof given !== 'string' || !order.includes(given) || !order.includes(level)) return false
  return isNumber(givenSource) && Number.isInteger(givenSource) && givenSource !== page && order.indexOf(given) > order.indexOf(level)
}

/** scorecard.banded: v7's review levels set from the page's sub-ratings (reviewBands), citing that page. */
function banded(config: ScorecardConfig, qol: Record<string, any>): Record<string, any> {
  const shared = config.numberSource.qualityOfLife
  if (!config.reviewBands || !shared) return qol
  let out = qol
  for (const [key, ratings, bands, kept, keptTop] of config.reviewBands) {
    // 9.92.0: the category ratings' own page (sub_ratings_source) when they come from another page than the overall rating.
    const source = numberSourceOf(config, 'qualityOfLife', qol, ratings[0])
    const values = ratings.map((rating) => qol[rating]).filter((value): value is number => isNumber(value) && value > 0 && value <= 5)
    if (values.length === 0 || !(isNumber(source) && Number.isInteger(source))) continue
    const mean = values.reduce((sum, value) => sum + value, 0) / values.length
    const level = bands.find(([bound]) => mean >= bound - 1e-9)![1]
    const given = out[key]
    if (kept.includes(given) || (keptTop.includes(given) && level === bands[0][1])) continue
    // (Not a level folded from the old questions it replaced: that is the reviews' reading, not a matter.)
    const folded = Object.keys(config.folds?.[key]?.from ?? {}).some((old) => out[old] !== undefined && out[old] !== null && out[old] !== '')
    if (!folded && findingFloor(key, given, level, out[`${key}${config.sourceSuffix}`], source)) continue
    if (given !== level || out[`${key}${config.sourceSuffix}`] !== source) out = { ...out, [key]: level, [`${key}${config.sourceSuffix}`]: source }
  }
  return out
}

/** Marks a score breakdown's option for a level set by sub-ratings (questionVariants): it stands as if rated. */
const RATED_VARIANT = '_rated_variant'

/**
 * scorecard.unrated_capped: a review level above the ordinary one with no sub-rating behind it counts as the ordinary
 * level (unratedCaps), given directly or read through the folds.
 */
function unratedCapped(config: ScorecardConfig, qol: Record<string, any>, _given: Record<string, any>): Record<string, any> {
  if (qol[RATED_VARIANT]) return qol
  let out = qol
  for (const [key, cap] of Object.entries(config.unratedCaps ?? {})) {
    const ratings = config.reviewBands?.find(([band]) => band === key)?.[1] ?? []
    const rated = ratings.some((rating) => isNumber(qol[rating]) && qol[rating] > 0 && qol[rating] <= 5)
    if (!rated && cap.above.includes(out[key])) {
      out = { ...out, [key]: cap.to }
      delete out[`${key}${config.sourceSuffix}`]
    }
  }
  return out
}

/**
 * scorecard.implied_levels: a level one answer implies of another (impliedLevels), citing what the first cites. v7: a
 * profit-heavy practice (regulators alleging it deceives or overcharges its customers) makes harm at least minor, and so
 * does an exploitative one.
 */
function impliedLevels(config: ScorecardConfig, answers: ScorecardAnswers): ScorecardAnswers {
  for (const rule of config.impliedLevels ?? []) {
    const part = answers[rule.score]
    const [key, levels] = rule.when
    const given = part?.[rule.key]
    if (part && typeof part === 'object' && levels.includes(part[key]) && (given === undefined || given === null || rule.from.includes(given))) {
      // keep_source (8.32.0): a grave matter lifted to serious keeps its own citation.
      const source = rule.keep_source ? part[`${rule.key}${config.sourceSuffix}`] : part[`${key}${config.sourceSuffix}`]
      answers[rule.score] = { ...part, [rule.key]: rule.to, [`${rule.key}${config.sourceSuffix}`]: source ?? null }
    }
  }
  return answers
}

// scorecard.WORKERS_ACTION: a theme can stand on a class, collective or representative action its workers brought.
const WORKERS_ACTION = /\b(?:class|collective|representative)[- ]actions?\b|\bclass settlement\b|\bPAGA\b/i

/** scorecard.theme_source: whether a theme's source can show one (v7 themesFromReviews); always without the evidence. */
function themeSource(config: ScorecardConfig, items: EvidenceSource[], source: unknown): boolean {
  const item = config.themesFromReviews ? items.find((entry) => entry.n === source) : undefined
  if (!item) return true
  return item.reviewKind === 'main' || WORKERS_ACTION.test(item.title ?? '')
}

/** scorecard.mission_reset: no social mission of its own (the agency answers); mission_first no better than ordinary. */
function missionReset(config: ScorecardConfig, impact: Record<string, any>): Record<string, any> {
  const out: Record<string, any> = { ...impact, ...config.agency }
  if (out.mission_first === 'mission_first' || out.mission_first === 'balanced') {
    out.mission_first = 'ordinary_business'
    delete out[`mission_first${config.sourceSuffix}`]
  }
  return out
}

/**
 * Answers with the rules code owns applied: overall sentiment follows the review rating when there is one (v6: weighed
 * by the reviews behind it); an industry with recognised harms takes harm at its top level and no social mission
 * (harmfulIndustry); a staffing agency or job board has no social mission of its own (agency, v6); job freedom from the
 * two questions it replaced (v6); v7's merged questions and review levels from the sub-ratings (folds, toThemes, reviewBands).
 */
/** scorecard.renamed_levels: a copy of the answers with renamed levels given their new names. */
function renamedLevels(config: ScorecardConfig, answers: ScorecardAnswers): ScorecardAnswers {
  const out = { ...(answers ?? {}) }
  for (const score of SCORE_NAMES) {
    const part = out[score]
    if (!part || typeof part !== 'object') continue
    const hits = Object.entries(config.levelRenames ?? {}).filter(([key, names]) => typeof part[key] === 'string' && own(names, part[key]))
    if (hits.length > 0) out[score] = { ...part, ...Object.fromEntries(hits.map(([key, names]) => [key, names[part[key]]])) }
  }
  return out
}

export function normalizeAnswers(config: ScorecardConfig, answers: ScorecardAnswers): ScorecardAnswers {
  const out = renamedLevels(config, answers)
  if (config.harmfulIndustry && out.impact?.impact_area === 'harmful_industry') out.impact = { ...out.impact, ...config.harmfulIndustry }
  else if (config.agency && out.impact?.agency && !out.audit?.registered_nonprofit) out.impact = missionReset(config, out.impact)
  impliedLevels(config, out)
  const given = { ...(out.qualityOfLife ?? {}) }
  const qol = unratedCapped(config, banded(config, deriveFolds(config, deriveJobFreedom(config, given))), given)
  const rating = weightedRating(config, qol)
  if (isNumber(rating) && rating > 0 && rating <= 5) {
    // 9.92.0 (numbers first): the weighed rating read at one decimal, as ratings are printed. Unrounded, a rating at a band's
    // edge above the ordinary 3.5 always fell a band (Tesla's 3.6 from 12,192 reviews weighed 3.59996: mixed beside "3.6").
    const shown = bandedRating(rating)
    qol.overall_sentiment = config.sentimentBands.find((band) => shown >= band.atLeast - 1e-9)?.level
    out.qualityOfLife = qol
  } else if (qol !== given) {
    out.qualityOfLife = qol
  }
  return out
}

/** scorecard.review_family: the review site an item is on ('glassdoor', 'indeed', ...). */
function reviewFamily(domain: string): string {
  const match = REVIEW_HOST.exec((domain ?? '').toLowerCase())
  return match ? match[0].replace(/^\.+|\.+$/g, '').split('.')[0] : ''
}

/** scorecard.review_count_for: a review page's count, else the most its site's other aggregate pages state, else assumed. */
function reviewCountFor(config: ScorecardConfig, evidence: EvidenceSource[], source: unknown): number {
  const item = evidence.find((x) => x.n === source)
  if (isNumber(item?.reviews)) return item.reviews
  const family = reviewFamily(item?.domain ?? '')
  const counts = evidence.filter((x) => x.reviewKind === 'main' && isNumber(x.reviews) && reviewFamily(x.domain) === family).map((x) => x.reviews as number)
  return counts.length > 0 ? Math.max(...counts) : config.reviewEvidence!.assumed_reviews
}

/** scorecard.review_counts: {n: reviews} for each employee review page the quality-of-life answers cite. */
export function reviewCounts(config: ScorecardConfig, qol: Record<string, any>, evidence: EvidenceSource[]): Record<string, number> {
  const cited = new Set<number>()
  for (const [key, value] of Object.entries(qol)) if (key.endsWith(config.sourceSuffix) && isNumber(value) && Number.isInteger(value)) cited.add(value)
  for (const { key } of config.lists.qualityOfLife ?? []) {
    for (const item of Array.isArray(qol[key]) ? qol[key] : []) if (isNumber(item?.source) && Number.isInteger(item.source)) cited.add(item.source)
  }
  const out: Record<string, number> = {}
  for (const n of [...cited].sort((a, b) => a - b)) {
    const kind = evidence.find((x) => x.n === n)?.reviewKind
    if (kind === 'main' || kind === 'interviews') out[String(n)] = reviewCountFor(config, evidence, n)
  }
  return out
}

/** scorecard.cited_sources: every evidence number the answers cite (question sources, list items, tags). */
function answersCitations(config: ScorecardConfig, answers: ScorecardAnswers): Set<number> {
  const out = new Set<number>()
  for (const score of SCORE_NAMES) {
    for (const [key, value] of Object.entries(answers?.[score] ?? {})) {
      if (key.endsWith(config.sourceSuffix) && isNumber(value) && Number.isInteger(value)) out.add(value)
      else if (Array.isArray(value)) for (const item of value) if (isNumber(item?.source) && Number.isInteger(item.source)) out.add(item.source)
    }
  }
  for (const tag of Array.isArray(answers?.tags) ? answers.tags : []) if (isNumber(tag?.source) && Number.isInteger(tag.source)) out.add(tag.source)
  return out
}

// The mission answers whose citations a mission claim stands on (scorecard.MISSION_CITES): mission_first only at these levels.
const MISSION_CITES: Array<[string, string[] | null]> = [['impact_area', null], ['mission_first', ['mission_first', 'balanced']], ['quantified_impact', null],
  ['systemic_change', null], ['potential_payoff', null]]

/**
 * Cited answers only: an answer needing a source (a claim about the employer's own record) without a real evidence
 * number (1..evidenceCount) falls back to its question's fallback; numbers and list items without one are dropped,
 * as are tags. An uncited legal issue takes its status, pattern and recency with it. With the evidence (its dates), a
 * time-bound question's answer citing a source dated before its window (config.dateWindows) falls back too.
 *
 * v6, with the evidence's meta (evidenceSources): a narrow review page counts as no source; review numbers count only
 * from an employee review site's aggregate page; each quality-of-life answer cited to such a page carries its review
 * count (`review_counts`); a mission claim whose every citation is the employer's own description falls back to no
 * mission unless it's a registered nonprofit (a register's record the answer cites) or a public body. context: a staffing
 * agency or job board (config.agency), when known.
 */
export function gateAnswers(config: ScorecardConfig, answers: ScorecardAnswers, evidenceCount: number, evidence?: EvidenceSource[], today = new Date(),
  context?: GateContext): { answers: ScorecardAnswers; dropped: number } {
  answers = renamedLevels(config, answers)
  const items = evidence ?? []
  const narrow = new Set(config.reviewEvidence?.narrow_kinds ?? [])
  // A source on a site research may not use (ResearchSites.ts, 2026-10-03) counts as none, in every version.
  const excluded = new Set(items.filter((item) => (item.reviewKind && narrow.has(item.reviewKind)) || item.blocked).map((item) => item.n))
  const valid = (source: unknown) => isNumber(source) && Number.isInteger(source) && source >= 1 && source <= evidenceCount && !excluded.has(source)
  // A time-bound question's answer citing a source dated before its window (the evidence's dates, when known).
  const tooOld = (key: string, source: unknown) => {
    const years = config.dateWindows?.[key]
    const dated = years && isNumber(source) ? items.find((item) => item.n === source)?.date : undefined
    if (!years || !dated) return false
    const cutoff = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()) - years * 365 * 86_400_000
    return Date.parse(`${dated}T00:00:00Z`) < cutoff
  }
  const suffix = config.sourceSuffix
  const out: ScorecardAnswers = {}
  let dropped = 0
  for (const score of SCORE_NAMES) {
    let part: Record<string, any> = { ...(answers?.[score] ?? {}) }
    if (score === 'qualityOfLife') part = deriveFolds(config, deriveJobFreedom(config, part))
    const shared = config.numberSource[score]
    for (const { key } of config.numbers[score] ?? []) {
      // 9.92.0: a category rating cites its own page when it has one (sub_ratings_source), every other number the shared page.
      const source = numberSourceOf(config, score, part, key)
      // v6: review numbers only from an employee review site's aggregate page.
      const notReviews = Boolean(config.reviewEvidence && items.length > 0 && shared && items.find((item) => item.n === source)?.reviewKind !== 'main')
      if (part[key] !== null && part[key] !== undefined && (!valid(source) || notReviews)) {
        part[key] = null
        dropped += 1
      }
    }
    for (const { key } of config.lists[score] ?? []) {
      const listed = Array.isArray(part[key]) ? part[key] : []
      const kept = listed.filter((item: any) => valid(item?.source) && themeSource(config, items, item?.source))
      dropped += listed.length - kept.length
      part[key] = kept
    }
    for (const question of config.questions[score]) {
      const answer = part[question.key]
      const source = part[`${question.key}${suffix}`]
      if (levelOf(question, answer)?.cite && (!valid(source) || tooOld(question.key, source))) {
        part[question.key] = question.fallback
        dropped += 1
        if (question.key === config.uncitedLegalKey) {
          Object.assign(part, config.legalReset)
        }
      }
    }
    if (config.reviewEvidence && items.length > 0 && score === 'qualityOfLife') part.review_counts = reviewCounts(config, part, items)
    out[score] = part
  }
  for (const key of ['tags', 'other_tags']) {
    const listed = Array.isArray(answers?.[key]) ? answers[key] : []
    out[key] = listed.filter((item: any) => valid(item?.source))
    dropped += listed.length - out[key].length
  }
  if (items.length > 0 && (config.missionSources || config.agency)) {
    // A register's record counts only when the answer cites it as the employer's.
    const cited = answersCitations(config, out)
    const registry = [...items].sort((a, b) => a.n - b.n).find((item) => item.registry && cited.has(item.n))
    if (registry) out.audit.registered_nonprofit = registry.n
    else delete out.audit.registered_nonprofit
  }
  if (config.missionSources && items.length > 0 && config.missionSources.areas.includes(out.impact?.impact_area) && !out.audit?.registered_nonprofit) {
    const impact = out.impact
    const sources = MISSION_CITES.filter(([key, levels]) => impact[key] !== undefined && impact[key] !== null && (levels === null || levels.includes(impact[key])))
      .map(([key]) => impact[`${key}${suffix}`])
    const cited = sources.filter((n) => valid(n)).map((n) => items.find((item) => item.n === n)).filter((item): item is EvidenceSource => Boolean(item))
    // A press release is the employer's own words too (evidence_meta.PRESS_WIRE, 2026-10-05).
    if (cited.length > 0 && cited.every((item) => (item.own || item.release) && !item.official)) {
      out.impact = missionReset(config, impact)
      dropped += 1
    }
  }
  if (config.agency && context) {
    if (context.agency) out.impact.agency = true
    else delete out.impact.agency
  }
  return { answers: normalizeAnswers(config, out), dropped }
}

// ── Scores ────────────────────────────────────────────────────────────────────────────────────────
function questionsFor(config: ScorecardConfig, score: ScoreName): Array<{ owner: ScoreName; question: Question }> {
  const own = config.questions[score].map((question) => ({ owner: score, question }))
  const shared = (config.shared[score] ?? []).map(({ owner, key }) => ({ owner, question: config.questions[owner].find((q) => q.key === key)! }))
  return [...own, ...shared]
}

export function featureNames(config: ScorecardConfig, score: ScoreName): string[] {
  const names: string[] = []
  for (const { owner, question } of questionsFor(config, score)) {
    if (unfitted(question)) continue
    const prefix = owner === score ? '' : `${owner}.`
    if (question.kind === 'category') {
      names.push(...question.levels.map((level) => `${prefix}${question.key}=${level.name}`))
    } else {
      names.push(prefix + question.key)
      if (question.unknown) names.push(`${prefix}${question.key}?`)
    }
  }
  for (const { key } of config.numbers[score] ?? []) names.push(key, `${key}?`)
  for (const { key, items, sign } of config.lists[score] ?? []) names.push(...items.map((item) => `${key}:${item}${sign > 0 ? '+' : '-'}`))
  return [...names, ...config.tags.map((tag) => `tag:${tag}`)]
}

/**
 * How the audit answers are weighed: for size (t, the answers it tempers) and for the seriousness of the most serious legal
 * matter (g, the answers it scales, and the seriousness answer). 1 weighs nothing.
 */
interface SizeTemper { t: number; questions: Set<string>; size: string; g: number; scaled: Set<string>; gravity: string }
const NOT_TEMPERED: SizeTemper = { t: 1, questions: new Set(), size: '', g: 1, scaled: new Set(), gravity: '' }

/** scorecard.gravity_factor: g for the seriousness answer (1 scales nothing) and the audit answers it scales. */
function gravityOf(config: ScorecardConfig, answers: ScorecardAnswers): Pick<SizeTemper, 'g' | 'scaled' | 'gravity'> {
  const gravity = config.gravity
  const level = gravity ? String(answers?.audit?.[gravity.question] ?? '') : ''
  const g = gravity?.factors[level] ?? 1
  // A grave matter weighs more (8.32.0), a technical one or a business dispute less.
  return gravity && g !== 1 ? { g, scaled: new Set(gravity.scales), gravity: level } : { g: 1, scaled: new Set(), gravity: '' }
}

/** scorecard.size_tempered: t for the employer's size (1 tempers nothing) and the audit answers it tempers; with the seriousness (gravityOf). */
function sizeTempered(config: ScorecardConfig, answers: ScorecardAnswers): SizeTemper {
  const temper = config.sizeTemper
  const audit = answers?.audit ?? {}
  const size = temper ? String(audit[temper.question] ?? '') : ''
  const t = temper?.t[size] ?? 1
  const gravity = gravityOf(config, answers)
  if (!temper || t >= 1) return { ...NOT_TEMPERED, ...gravity }
  const hit = new Set(Object.entries(temper.tempered).filter(([key, levels]) => levels.includes(audit[key])).map(([key]) => key))
  return { t, size, questions: new Set([...hit].filter((key) => !temper.temperedWith[key] || hit.has(temper.temperedWith[key]))), ...gravity }
}

/** What a not-found answer counts as: the ordinary answer's goodness (v5), else a flat 0.5. */
function referenceGoodness(config: ScorecardConfig, question: Question): number {
  const level = config.reference?.questions[question.key]
  const goodness = level === undefined ? undefined : levelOf(question, level)?.goodness
  return isNumber(goodness) ? goodness : 0.5
}

/** The goodness a scaled question is multiplied by: its scaler's answer's (not found: the ordinary answer's). */
function scalerGoodness(config: ScorecardConfig, answers: ScorecardAnswers, key: string): number {
  for (const score of SCORE_NAMES) {
    const question = config.questions[score].find((q) => q.key === key)
    if (question) {
      const goodness = levelOf(question, answers?.[score]?.[key])?.goodness
      return isNumber(goodness) ? goodness : referenceGoodness(config, question)
    }
  }
  throw new Error(`Scorecard: no question ${key} to scale by`)
}

/**
 * Whether an answer earns a medal: it's at or above its question's ordinary answer (for a category, worth at least the
 * ordinary category). The tray links sources only behind these.
 */
function earnsMedal(config: ScorecardConfig, owner: ScoreName, question: Question, value: unknown): boolean {
  const ordinary = config.reference?.questions[question.key]
  if (ordinary === undefined || value === undefined || value === null || value === config.unknown) return true
  if (question.kind === 'category') {
    const { features: names, weights } = config.points[owner]
    const weight = (level: unknown) => weights[names.indexOf(`${question.key}=${level}`)] ?? 0
    return weight(value) >= weight(ordinary)
  }
  const goodness = levelOf(question, value)?.goodness
  const ordinaryGoodness = levelOf(question, ordinary)?.goodness
  return !isNumber(goodness) || !isNumber(ordinaryGoodness) || goodness >= ordinaryGoodness
}

/** The ordinary employer (v5): every question's ordinary answer, the ordinary numbers, no list items and no tags. */
export function referenceAnswers(config: ScorecardConfig): ScorecardAnswers | null {
  const reference = config.reference
  if (!reference) return null
  const out: ScorecardAnswers = { tags: [], other_tags: [] }
  for (const score of SCORE_NAMES) {
    const part: Record<string, unknown> = {}
    for (const question of config.questions[score]) {
      if (reference.questions[question.key] !== undefined) part[question.key] = reference.questions[question.key]
    }
    for (const { key } of config.numbers[score] ?? []) {
      if (isNumber(reference.numbers[key])) part[key] = reference.numbers[key]
    }
    for (const { key } of config.lists[score] ?? []) part[key] = []
    out[score] = part
  }
  return normalizeAnswers(config, out)
}

/** What each answer's points are measured against: the ordinary employer's features (v5), else the practice average. */
function baselineFeatures(config: ScorecardConfig, score: ScoreName): number[] {
  const reference = referenceAnswers(config)
  if (reference) return features(config, reference, score)
  return config.featureMeans?.[score] ?? config.points[score].features.map(() => 0)
}

function features(config: ScorecardConfig, answers: ScorecardAnswers, score: ScoreName, temper: SizeTemper = NOT_TEMPERED): number[] {
  const normalized = normalizeAnswers(config, answers)
  const out: number[] = []
  for (const { owner, question } of questionsFor(config, score)) {
    if (unfitted(question)) continue
    const answer = normalized[owner]?.[question.key]
    if (question.kind === 'category') {
      out.push(...question.levels.map((level) => (answer === level.name ? 1 : 0)))
      continue
    }
    let goodness = levelOf(question, answer)?.goodness
    const known = isNumber(goodness)
    const factor = (temper.questions.has(question.key) ? temper.t : 1) * (temper.scaled.has(question.key) ? temper.g : 1)
    if (known && owner === 'audit' && factor !== 1) {
      // 9.13.0 (sizeTemper.anchor 'ordinary'): a finding counts factor of its shortfall from the ordinary answer, not from the
      // best one, which let a tempered `serious_problems` overtake an untempered `normal` once t fell; the same where the
      // ordinary answer is the best.
      const anchor = config.sizeTemper?.anchor === 'ordinary' ? Math.min(1, referenceGoodness(config, question)) : 1
      goodness = goodness! < anchor ? anchor - factor * (anchor - goodness!) : 1 - factor * (1 - goodness!)
    }
    if (known && owner === 'qualityOfLife') {
      // v6: an answer from reviews counts for the reviews behind it (overall sentiment follows the rating, weighed already).
      const qol = normalized.qualityOfLife ?? {}
      const derived = question.key === 'overall_sentiment' && isNumber(qol[config.reviewRating])
      const w = derived ? 1 : answerReviewWeight(config, qol, question.key)
      if (w < 1) goodness = referenceGoodness(config, question) + w * (goodness! - referenceGoodness(config, question))
    }
    let value = known ? goodness! : referenceGoodness(config, question)
    const scaler = config.scaledBy?.[question.key]
    if (scaler) value *= scalerGoodness(config, normalized, scaler)
    out.push(value)
    if (question.unknown) out.push(known ? 0 : 1)
  }
  const part = normalized[score] ?? {}
  const toUnit = (value: number, scale: number) => (scale === 5 ? (value - 1) / 4 : value / 100)
  for (const { key, scale } of config.numbers[score] ?? []) {
    const value = part[key]
    const known = isNumber(value) && value > 0 && value <= scale
    const ordinary = config.reference?.numbers[key]
    const used = known ? value : isNumber(ordinary) ? ordinary : null
    let scaled = used !== null ? toUnit(used, scale) : 0.5
    // v6: a review number counts for the reviews behind it.
    const w = known && isNumber(ordinary) ? answerReviewWeight(config, part, key) : 1
    if (w < 1) scaled = toUnit(ordinary!, scale) + w * (scaled - toUnit(ordinary!, scale))
    out.push(Math.min(1, Math.max(0, scaled)), known ? 0 : 1)
  }
  for (const { key, items } of config.lists[score] ?? []) {
    const chosen = new Map<unknown, number>()
    for (const item of Array.isArray(part[key]) ? part[key] : []) chosen.set(item?.item, itemReviewWeight(config, part, item?.source))
    out.push(...items.map((item) => chosen.get(item) ?? 0))
  }
  const tags = new Set((Array.isArray(normalized.tags) ? normalized.tags : []).map((tag: any) => tag?.tag))
  return [...out, ...config.tags.map((tag) => (tags.has(tag) ? 1 : 0))]
}

/**
 * scorecard.soft_ceiling: unchanged up to the knee, then bent (slope 1 at the knee), so strong employers keep their order
 * instead of tying at 100: toward 100 without reaching it, or, given `top` (the score's highest lifted value), reaching
 * 100 exactly there (8.27.0).
 */
/** A score after the config's re-balance for its name (as it is when there is none): straight lines between the knots. */
export function rebalanced(config: Pick<ScorecardConfig, 'rebalance'>, score: ScoreName, value: number): number {
  const knots = config.rebalance?.[score]
  if (!knots || knots.length < 2) return value
  for (let i = 1; i < knots.length; i += 1) {
    const [x0, y0] = knots[i - 1]
    const [x1, y1] = knots[i]
    if (value <= x1) return x1 === x0 ? y1 : y0 + ((value - x0) * (y1 - y0)) / (x1 - x0)
  }
  return knots[knots.length - 1][1]
}

export function softCeiling(value: number, knee: number, top?: number): number {
  if (knee >= 100) return Math.min(100, value)
  if (value <= knee) return value
  const room = 100 - knee
  const bent = 1 - Math.exp(-(value - knee) / room)
  if (top !== undefined && top > knee) return Math.min(100, knee + room * bent / (1 - Math.exp(-(top - knee) / room)))
  return knee + room * bent
}

/** How much of a score's scorecard the evidence settled (0-1): answers that aren't unknown, and the numbers found. */
export function knownShare(config: ScorecardConfig, answers: ScorecardAnswers, score: ScoreName): number {
  const part = answers?.[score] ?? {}
  const known = config.questions[score].filter((q) => q.unknown).map((q) => part[q.key] !== null && part[q.key] !== undefined && part[q.key] !== config.unknown)
  known.push(...(config.numbers[score] ?? []).map(({ key }) => isNumber(part[key])))
  return known.length > 0 ? known.filter(Boolean).length / known.length : 1
}

function ownerOf(config: ScorecardConfig, key: string): ScoreName | null {
  if (config.gravity && key === config.gravity.question) return 'audit'
  for (const score of SCORE_NAMES) {
    if (config.questions[score].some((q) => q.key === key)
      || (config.numbers[score] ?? []).some((n) => n.key === key)
      || (config.lists[score] ?? []).some((l) => l.key === key)) {
      return score
    }
  }
  return null
}

function matches(config: ScorecardConfig, answers: ScorecardAnswers, condition: Condition): boolean {
  for (const [key, wanted] of Object.entries(condition)) {
    const owner = ownerOf(config, key)
    if (!owner) return false
    let value = answers?.[owner]?.[key]
    // A question the answers predate (added to the scorecard later) counts as its ordinary answer, as in the points.
    if ((value === undefined || value === null) && config.questions[owner]?.some((question) => question.key === key)) value = config.reference?.questions[key]
    if (Array.isArray(value)) {
      if (!value.some((item: any) => wanted.includes(item?.item))) return false
    } else if (!wanted.includes(value)) {
      return false
    }
  }
  return true
}

/**
 * Points the legal record gives back (scorecard.legal_cluster_restore): (1 - alpha) of every shortfall but the largest.
 * x: the features as scored (weighed for size).
 */
function clusterRestore(config: ScorecardConfig, score: ScoreName, x: number[], answers: ScorecardAnswers): number {
  const cluster = config.legalCluster
  if (!cluster) return 0
  const { features: names, weights } = config.points[score]
  const matters = new Map<string, number[]>()
  for (const key of cluster.questions.filter((k) => names.includes(k))) {
    const value = weights[names.indexOf(key)] * (1 - x[names.indexOf(key)])
    if (value > 0) {
      const matter = legalMatter(config, answers, key)
      matters.set(matter, [...(matters.get(matter) ?? []), value])
    }
  }
  let restore = 0
  for (const values of matters.values()) {
    if (values.length > 1) restore += values.reduce((sum, value) => sum + value, 0) - Math.max(...values)
  }
  return (1 - cluster.alpha) * restore
}

/**
 * Which matter a legal-record answer is about (scorecard.legal_matter): the evidence item it cites; status and recency
 * describe the most serious matter, so they go with its. Uncited answers share one matter.
 */
function legalMatter(config: ScorecardConfig, answers: ScorecardAnswers, key: string): string {
  const cluster = config.legalCluster
  // The model reports several separate matters: each answer is its own (counted in full).
  if (Object.entries(cluster?.distinct_when ?? {}).some(([question, levels]) => levels.includes(answers?.audit?.[question]))) return key
  if (!cluster?.by_source) return 'one'
  const owner = cluster.describes?.[key] ?? key
  const source = answers?.audit?.[`${owner}${config.sourceSuffix}`]
  return typeof source === 'number' && Number.isInteger(source) ? String(source) : 'uncited'
}

/** The rules after the answers, for one employer's score: what turns its answers' fitted points into the score. */
interface AfterAnswers {
  /**
   * The score for fitted points (the answers' weighted sum and the intercept), the score before the re-balance (`raw`),
   * the score before any floor (and the re-balance), and whether the soft ceiling bent it.
   */
  apply: (points: number) => { value: number; raw: number; unfloored: number; bent: boolean }
  /** How much of the scorecard the evidence settled (knownShare), when the score has a trust level. */
  known?: number
  /** The red flags that apply, in the scorecard's order (their conditions in `matched`), and the share of the score above scoreFloor they take. */
  penalties: string[]
  matched: Condition[]
  take: number
  /** Whether a red flag that applies was weighed for the employer's size. */
  weighed: boolean
  /** The floors that apply. */
  floors: number[]
}

/**
 * scorecard.penalty_review_weight: a red flag made only of review-based answers takes the review weight behind them (the
 * least of its answers'; for a theme, its items' most). 1 otherwise.
 */
function penaltyReviewWeight(config: ScorecardConfig, answers: ScorecardAnswers, condition: Condition): number {
  if (!config.reviewEvidence) return 1
  const qol = answers?.qualityOfLife ?? {}
  const weights: number[] = []
  for (const [key, levels] of Object.entries(condition)) {
    if (ownerOf(config, key) !== 'qualityOfLife') return 1
    const value = qol[key]
    if (Array.isArray(value)) {
      const matching = value.filter((item: any) => levels.includes(item?.item)).map((item: any) => itemReviewWeight(config, qol, item?.source))
      weights.push(matching.length > 0 ? Math.max(...matching) : 1)
    } else if (key === 'overall_sentiment' && isNumber(qol[config.reviewRating])) {
      weights.push(1)
    } else {
      weights.push(answerReviewWeight(config, qol, key))
    }
  }
  return weights.length > 0 ? Math.min(...weights) : 1
}

function afterAnswers(config: ScorecardConfig, answers: ScorecardAnswers, score: ScoreName, temper: SizeTemper): AfterAnswers {
  const { fittedMean, factor, targetMean } = config.stretch[score]
  const lift = config.lift[score] ?? 0
  const knee = config.ceilingKnee ?? 100
  const trust = config.trustAt[score]
  const known = trust !== undefined ? knownShare(config, answers, score) : undefined
  const neutral = config.neutral[score] ?? 50
  let multiplier = 1
  let weighed = false
  const penalties: string[] = []
  const matched: Condition[] = []
  // The legal record's red flags don't stack within one matter: only each matter's largest takes its share (after the
  // others, matters in scorecard.py's order).
  const clusterTakes = new Map<string, number>()
  for (const penalty of config.penalties) {
    if (penalty.score === score && matches(config, answers, penalty.when)) {
      const tempered = Boolean(penalty.sizeTempered) && temper.t < 1
      const lighter = Boolean(penalty.gravityScaled) && temper.g !== 1
      const share = penalty.take * (penalty.sizeTempered ? temper.t : 1) * (lighter ? temper.g : 1) * penaltyReviewWeight(config, answers, penalty.when)
      if (penalty.cluster === 'legal') {
        const matter = legalMatter(config, answers, Object.keys(penalty.when)[0])
        clusterTakes.set(matter, Math.max(clusterTakes.get(matter) ?? 0, share))
      }
      else multiplier *= 1 - share
      weighed ||= tempered
      penalties.push(lighter ? `${penalty.label} (${config.gravity!.flagWords[temper.gravity]})` : penalty.label)
      matched.push(penalty.when)
    }
  }
  for (const matter of [...clusterTakes.keys()].sort()) multiplier *= 1 - clusterTakes.get(matter)!
  const take = multiplier < 1 ? config.maxTake * (1 - multiplier) : 0
  const floors = config.floors.filter((rule) => rule.score === score && matches(config, answers, rule.when)).map((rule) => rule.floor)
  const apply = (points: number) => {
    const lifted = Math.max(0, targetMean + (Math.max(0, points) - fittedMean) * factor) + lift
    let value = softCeiling(lifted, knee, config.ceilingTop?.[score])
    if (trust !== undefined) value = neutral + (value - neutral) * Math.min(1, known! / trust)
    if (multiplier < 1) value = withFindings(config, value, take)
    const unfloored = value
    for (const floor of floors) value = Math.max(value, floor)
    if (config.scoreRange) value = Math.min(config.scoreRange[1], Math.max(config.scoreRange[0], value))
    // The re-balance comes last; the breakdown's start and shares are taken before it (`raw`, `unfloored`), and what it
    // adds is a line of its own.
    return { value: rebalanced(config, score, value), raw: value, unfloored, bent: lifted > knee }
  }
  return { apply, known, penalties, matched, take, weighed, floors }
}

/**
 * The three scores for gated answers (gateAnswers): fitted points (a big employer's exposure answers weighed for its
 * size), stretched to legacy's spread; lifted a little and softly capped (nothing is clipped at 100 on the way;
 * softCeiling bends the top); pulled toward neutral when little is known ("limited information"); multiplied down by
 * each serious flag (at most maxTake of the score, softly floored at scoreFloor; exposure flags weighed for size); then
 * floored by the floor rules (an ordinary business doing no harm stays at 50+ on impact).
 */
export function scoreScorecard(given: ScorecardConfig, gatedAnswers: ScorecardAnswers): ScorecardScores {
  const config = configFor(given, gatedAnswers)
  const answers = normalizeAnswers(config, gatedAnswers)
  const temper = sizeTempered(config, answers)
  const result: ScorecardScores = { audit: 0, impact: 0, qualityOfLife: 0, auditLimited: false, qualityOfLifeLimited: false, penalties: [], auditPenaltyShare: 0 }
  for (const score of SCORE_NAMES) {
    if (config.medals && score === 'impact') {
      // v11: its medals, then the re-balance when one is fitted for Impact (one rank shows one number in every score).
      result.impact = rebalanced(config, 'impact', medalImpact(config.medals, answers))
      continue
    }
    const { intercept, weights } = config.points[score]
    const x = features(config, answers, score, temper)
    const after = afterAnswers(config, answers, score, temper)
    result[score] = after.apply(intercept + x.reduce((sum, value, i) => sum + value * weights[i], 0) + clusterRestore(config, score, x, answers)).value
    if (after.known !== undefined && score === 'audit') result.auditLimited = after.known < config.limitedBelow
    if (after.known !== undefined && score === 'qualityOfLife') result.qualityOfLifeLimited = after.known < config.limitedBelow
    result.penalties.push(...after.penalties)
    if (score === 'audit' && after.take > 0) result.auditPenaltyShare = Math.round(after.take * 100)
    if (config.medals) result[score] = withSidePoints(config, result[score], sidePoints(config.medals, answers, score))
  }
  return config.layer ? withLayer(config, gatedAnswers, result) : result
}

/**
 * The answers the layer reads: the gated answers, with each Impact medal answer as it counts (countedLevels: Reach and Impact
 * Measurement no higher than their categories' best, a harmful business's medals as nothing found), so the table credits what
 * the scorecard counts and the tray's chosen level (2026-10-10_vibe_server_port, part 9). The type of organisation stays as
 * answered (it's what the employer is, not a medal it earns); an answer not given stays absent, and so does a stored null
 * (9.76.1: a null holds no level, item or fact, hand_score writes nothing found explicitly for every medal question it
 * asks, and ScoreLayer reads a null as not answered, so it was the question not asked, never nothing found).
 */
export function layerAnswersOf(config: ScorecardConfig, gatedAnswers: ScorecardAnswers): ScorecardAnswers {
  if (!config.medals) return gatedAnswers
  const counted = countedLevels(config.medals, normalizeAnswers(config, gatedAnswers))
  const impact = { ...(gatedAnswers?.impact ?? {}) }
  for (const question of config.medals.questions) {
    if (question.owner !== 'impact' || question.key === 'organisation_type' || impact[question.key] == null) continue
    impact[question.key] = counted.get(question.key)!.name
  }
  return { ...gatedAnswers, impact }
}

/**
 * 9.18.0: the scores fitted to the readers' grades (ScoreLayer.ts) from the scorecard's own, which stay as `base`; the
 * table reads the gated answers as stored, before the scorer's own rules (as it was fitted). Shown scores stay in 0-100.
 */
function withLayer(config: ScorecardConfig, gatedAnswers: ScorecardAnswers, result: ScorecardScores): ScorecardScores {
  const base = { audit: result.audit, qualityOfLife: result.qualityOfLife, impact: result.impact }
  const layered = layeredScores(config.layer!, layerAnswersOf(config, gatedAnswers), base)
  const shown = (value: number) => Math.min(100, Math.max(0, value))
  return { ...result, audit: shown(layered.audit), qualityOfLife: shown(layered.qualityOfLife), impact: shown(layered.impact), overall: layered.overall, base }
}

/** A fitted score with its medal questions' points added (v11), within the score's range. */
function withSidePoints(config: ScorecardConfig, value: number, side: number): number {
  return side === 0 ? value : Math.min(config.scoreRange?.[1] ?? 100, value + side)
}

// ── The breakdown for the UI ─────────────────────────────────────────────────────────────────────
export interface ScorecardLabels {
  /** levels: each answer in words (the UI's wording, attributed to the sources); names: short names where set. */
  questions: Record<string, { label: string; ask: string; levels: Record<string, string>; names?: Record<string, string> }>
  /** levels: a rating's or share's named levels, [at least, name], lowest first (the tray shows the number beside the name). */
  numbers: Record<string, { label: string; ask: string; levels?: Array<[number, string]> }>
  lists: Record<string, { label: string; ask: string; items: Record<string, string> }>
  tags: Record<string, string>
  unknown: string
}

/** An evidence item an answer cites, for the breakdowns' source links. */
export interface CitedSource {
  n: number
  title: string
  domain: string
  url: string
  /** Set when the answer cites nothing itself: the question whose cited source this is (its label). */
  via?: string
  /** For the citations drawer (2026-10-05): a short excerpt of the search result, the date the page states, its section. */
  excerpt?: string
  published?: string
  section?: string
  /** Filled in when the tray is served: what the research searched for, and the day it ran. */
  search?: string[]
  retrieved?: string
  /**
   * The passage of this source the answer rests on (the owner's ask, 2026-10-05): one the claim checker quoted when it
   * found the answer supported ('checked'), or the one that best matches the answer's number or words ('matched').
   */
  passage?: string
  passageKind?: 'checked' | 'matched'
}

/** One question's part in a score: its answer in words, its share of the score (0 or more), and its sources. */
export interface ScoreAnswerStep {
  key: string
  label: string
  ask: string
  answer: string
  known: boolean
  /** Its share of the score: what its answer earns above its question's lowest answer (which earns 0). */
  points: number
  sources?: CitedSource[]
  /** Nothing found, or not settled: what the research checked ("Checked ... (12 results): nothing found"). */
  checked?: string
  /** v11: the fact in its cited item that meets the medal's threshold, in a few words ("CMS 5-star rating"). */
  fact?: string
}

/**
 * A score as a sum: the starting score, then each question's share, adding up to the score exactly. Nothing is taken
 * away: the rules that make the shares smaller or set where the score starts (findings, the soft ceiling, limited
 * information, a floor) are named in `notes`, in words.
 */
export interface ScoreExplanation {
  /**
   * The starting score: this employer's score with the lowest answer to every question, its own rules applied (the
   * lift; limited information can raise it). Every answer adds to it.
   */
  base: number
  /** Each question's share. */
  answers: ScoreAnswerStep[]
  /** What a rule adds after the answers (a floor that lifts the score). base + answers + added = final. */
  added: Array<{ label: string; points: number }>
  /** The rules that shaped this employer's score, in words: weighed for size, soft ceiling, limited information, findings. */
  notes: string[]
  final: number
  /** Every source the score's answers cite. */
  sources?: CitedSource[]
}

const humanize = (value: string) => value.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())

function featureGroup(name: string): string {
  const bare = name.replace(/^(audit|qualityOfLife|impact)\./, '')
  if (bare.startsWith('tag:')) return 'tags'
  return bare.split(/[=:]/)[0].replace(/\?$/, '')
}

/** Whether this scoring reads answers stored under a scorecard version (its own, or one it reads as they are). */
export function readsAnswers(config: ScorecardConfig, scorecardVersion: string): boolean {
  return scorecardVersion === config.scorecardVersion || (config.reads ?? []).includes(scorecardVersion)
}

// A harmful business as the tray and breakdown name it (scorecard v11): in the tray's neutral words, while the model is asked
// with the blunter definitions (citationCues). Such an employer is hidden on the live site; dev mode shows it.
const HARMFUL_SHOWN: Record<string, string> = {
  // 2026-10-17 (the owner: no accusations in the tray): the category, not a claim about the employer.
  core: 'a core business in weapons, high-cost lending, gambling, crypto, surveillance or another line of work the scorecard leaves out',
  ties: 'present-day income from military, defence or police work, or from those lines of business',
}

// What changes how much a legal answer weighs, named by kind (the tray's Seriousness note).
const SERIOUSNESS_WORDS: Record<string, string> = {
  technical: 'a paperwork or procedural matter', business_dispute: 'a dispute between companies', grave: 'the most serious kind of matter',
}

// An earlier scorecard's frozen files (prompts/company_ai_<version>/), kept when a later one couldn't read its answers:
// v10's since v11's adoption (2026-10-07), until every employer has been asked again.
const frozenConfigs = new Map<string, ScorecardConfig | null>()

/**
 * The config that reads a stored scorecard's answers: the live one, or the frozen config of the scorecard they were written
 * under, so an employer not yet asked again keeps the breakdown of the scores it keeps; null when there's neither.
 */
export function scorecardConfigFor(scorecardVersion: string): ScorecardConfig | null {
  const live = loadScorecardConfig()
  if (readsAnswers(live, scorecardVersion)) return live
  if (!/^v\d+$/.test(scorecardVersion)) return null
  if (!frozenConfigs.has(scorecardVersion)) {
    const file = CONFIG_DIRS.map((dir) => path.join(path.dirname(dir), `company_ai_${scorecardVersion}`, 'scorecard.json')).find((candidate) => existsSync(candidate))
    const config = file ? JSON.parse(readFileSync(file, 'utf8')) as ScorecardConfig : null
    if (config) applyTrayWording(config)
    frozenConfigs.set(scorecardVersion, config && config.scorecardVersion === scorecardVersion ? config : null)
  }
  return frozenConfigs.get(scorecardVersion) ?? null
}

function citedSources(numbers: unknown[], evidence: EvidenceSource[] | undefined): CitedSource[] {
  const seen = new Set<number>()
  const out: CitedSource[] = []
  for (const n of numbers) {
    const item = isNumber(n) ? evidence?.find((source) => source.n === n) : undefined
    if (item && /^https?:\/\//i.test(item.url) && !item.blocked && !seen.has(item.n)) {
      seen.add(item.n)
      out.push({ n: item.n, title: item.title, domain: item.domain, url: item.url, ...(item.excerpt ? { excerpt: item.excerpt } : {}),
        ...(item.date ? { published: item.date } : {}), ...(item.section ? { section: item.section } : {}) })
    }
  }
  return out
}

/**
 * The sources behind a step's answer: a question's own citation (or, when it cites none, the citation of the answer it
 * builds on, marked `via`), the shared review-numbers citation for a number, each found item's for a list (only `items`
 * when given), each tag's for recognitions. Every answer shows its sources, findings included (the user's call,
 * 2026-10-02: "show sources whenever possible").
 */
function answerSources(config: ScorecardConfig, score: ScoreName, answers: ScorecardAnswers, key: string, evidence?: EvidenceSource[], items?: string[]): CitedSource[] {
  if (!evidence || evidence.length === 0) return []
  const suffix = config.sourceSuffix
  if (key === 'tags') {
    const tags = (Array.isArray(answers.tags) ? answers.tags : []).filter((tag: any) => config.tags.includes(tag?.tag) && (!items || items.includes(tag?.tag)))
    return citedSources(tags.map((tag: any) => tag?.source), evidence)
  }
  if ((config.lists[score] ?? []).some((list) => list.key === key)) {
    const found = (Array.isArray(answers[score]?.[key]) ? answers[score][key] : []).filter((item: any) => !items || items.includes(item?.item))
    return citedSources(found.map((item: any) => item?.source), evidence)
  }
  if ((config.numbers[score] ?? []).some((number) => number.key === key)) {
    return citedSources([numberSourceOf(config, score, answers[score], key)], evidence)
  }
  const found = questionsFor(config, score).find(({ question }) => question.key === key)
  if (!found) return []
  const own = citedSources([answers[found.owner]?.[`${key}${suffix}`]], evidence)
  if (own.length > 0) return own
  // Unknown or not covered: nothing to point at.
  const value = answers[found.owner]?.[key]
  if (value === undefined || value === null || value === config.unknown) return []
  for (const related of config.relatedSources?.[key] ?? []) {
    const owner = ownerOf(config, related)
    const sources = owner ? citedSources([answers[owner]?.[`${related}${suffix}`]], evidence) : []
    if (sources.length > 0) return sources.map((source) => ({ ...source, via: config.labels?.questions[related]?.label ?? related }))
  }
  return []
}

/**
 * What the research checked behind an answer that found nothing or didn't settle the question: "Checked web search for
 * lawsuits... (12 results) and SEC EDGAR filings... (0 results): nothing found." counts: results per evidence section.
 */
function checkedNote(config: ScorecardConfig, score: ScoreName, answers: ScorecardAnswers, key: string, known: boolean, counts?: Record<string, number>): string | undefined {
  const checks = config.checks
  if (!checks?.questions[key]) return undefined
  const isList = key === 'tags' || (config.lists[score] ?? []).some((list) => list.key === key)
  const isNumber = (config.numbers[score] ?? []).some((number) => number.key === key)
  let outcome: string | undefined
  if (isList) outcome = known ? undefined : 'none noted'
  else if (isNumber) outcome = known ? undefined : 'not covered in the results'
  else if (!known) outcome = 'not settled by the results'
  else {
    const found = questionsFor(config, score).find(({ question }) => question.key === key)
    const value = found ? answers[found.owner]?.[key] : undefined
    if ((checks.nothingFound[key] ?? []).includes(String(value))) outcome = 'nothing found'
  }
  if (!outcome) return undefined
  const parts = checks.questions[key].flatMap((name) => {
    const section = checks.sections[name]
    if (!section) return []
    const n = counts?.[section.title]
    return [`${section.label}${n === undefined ? '' : ` (${n} ${n === 1 ? 'result' : 'results'})`}`]
  })
  return parts.length > 0 ? `Checked ${parts.join(' and ')}: ${outcome}.` : undefined
}

function answerStep(config: ScorecardConfig, score: ScoreName, answers: ScorecardAnswers, key: string, points: number): ScoreAnswerStep {
  const labels = config.labels
  const unknownText = labels?.unknown ?? 'Not covered in the research'
  if (key === 'tags') {
    const chosen = (Array.isArray(answers.tags) ? answers.tags : []).map((tag: any) => String(tag?.tag ?? '')).filter((tag: string) => config.tags.includes(tag))
    return { key, label: 'Recognitions', ask: 'Certifications and ownership that count in its favour.', points, known: chosen.length > 0,
      answer: chosen.length > 0 ? chosen.map((tag: string) => labels?.tags[tag] ?? humanize(tag)).join('; ') : 'None yet' }
  }
  const number = (config.numbers[score] ?? []).find((n) => n.key === key)
  if (number) {
    const value = answers[score]?.[key]
    const known = isNumber(value) && value > 0 && value <= number.scale
    return { key, label: labels?.numbers[key]?.label ?? humanize(key), ask: labels?.numbers[key]?.ask ?? '', points, known,
      answer: known ? medalWords(numberMedal(config, key, value), numberLevel(config, key, value)) : unknownText }
  }
  const list = (config.lists[score] ?? []).find((l) => l.key === key)
  if (list) {
    const chosen = (Array.isArray(answers[score]?.[key]) ? answers[score][key] : []).map((item: any) => String(item?.item ?? '')).filter((item: string) => list.items.includes(item))
    const names = chosen.map((item: string) => labels?.lists[key]?.items[item] ?? humanize(item)).join('; ')
    // A complaint theme earns its points unless reviews raise it: its items are named for what they're about.
    return { key, label: labels?.lists[key]?.label ?? humanize(key), ask: labels?.lists[key]?.ask ?? '', points, known: chosen.length > 0,
      answer: list.sign < 0 ? `${list.items.length - chosen.length} of ${list.items.length} earned` : chosen.length > 0 ? names : 'None yet' }
  }
  const found = questionsFor(config, score).find(({ question }) => question.key === key)
  const value = found ? answers[found.owner]?.[key] : undefined
  const known = value !== undefined && value !== null && value !== config.unknown
  return { key, label: labels?.questions[key]?.label ?? humanize(key), ask: labels?.questions[key]?.ask ?? '', points, known,
    answer: known ? medalWords(medalOf(config, found!.owner, found!.question, value), labels?.questions[key]?.names?.[String(value)] || humanize(String(value)),
      stepTitle(config, key, value)) : unknownText }
}

const SIZE_WORDS: Record<string, string> = { large_1000_plus: '1,000+', medium_100_to_999: '100-999' }
const wholePercent = (share: number) => `${Math.round(share * 100)}%`

/**
 * A score's fitted points by feature group (a question, number, list or the tags): its answers' weighted features,
 * weighed for size as scored. A question that scales others (mission centrality scales a mission's reach, depth of
 * need...) earns its points through them, so its group also counts theirs: it's credited with what it unlocks, as they
 * are with what they add (the shares still add up to the score: they're shared out in proportion).
 */
function groupPoints(config: ScorecardConfig, someAnswers: ScorecardAnswers, score: ScoreName): Map<string, number> {
  const normalized = normalizeAnswers(config, someAnswers)
  const x = features(config, normalized, score, sizeTempered(config, normalized))
  const { weights, features: names } = config.points[score]
  const own = new Map<string, number>()
  names.forEach((name, i) => own.set(featureGroup(name), (own.get(featureGroup(name)) ?? 0) + weights[i] * x[i]))
  const out = new Map(own)
  for (const [scaled, scaler] of Object.entries(config.scaledBy ?? {})) {
    if (out.has(scaler) && own.has(scaled)) out.set(scaler, out.get(scaler)! + own.get(scaled)!)
  }
  return out
}

function withAnswer(answers: ScorecardAnswers, owner: string, key: string, value: unknown): ScorecardAnswers {
  return { ...answers, [owner]: { ...(answers[owner] ?? {}), [key]: value } }
}

/**
 * The answers a question could have had, each as the employer's answers with it instead: its levels, and not found
 * where the question allows it or the answer is missing. Overall sentiment follows the review rating when there is
 * one, so it's varied without the rating (followsRating).
 */
function questionVariants(config: ScorecardConfig, answers: ScorecardAnswers, owner: ScoreName, question: Question, given: ScorecardAnswers = answers):
  { followsRating: boolean; setBy?: 'rating' | 'subRatings'; variants: Array<{ value: string; answers: ScorecardAnswers }> } {
  const now = answers[owner]?.[question.key]
  const missing = now === undefined || now === null
  const values = [...question.levels.map((level) => level.name), ...(question.unknown || missing ? [config.unknown] : [])]
  if (!missing && !values.includes(String(now))) values.push(String(now))
  const qol = answers.qualityOfLife ?? {}
  const bySentiment = owner === 'qualityOfLife' && question.key === 'overall_sentiment' && isNumber(qol[config.reviewRating])
  // v7: a level the page's sub-ratings set (reviewBands), unless it's one a rating can't show.
  const band = owner === 'qualityOfLife' ? config.reviewBands?.find(([key]) => key === question.key) : undefined
  const bySubRatings = Boolean(band && isNumber(numberSourceOf(config, 'qualityOfLife', qol, band[1][0])) && !band[3].includes(now)
    && band[1].some((key) => isNumber(qol[key]) && qol[key] > 0 && qol[key] <= 5)
    // 9.94.0: a finding's floor that stands over the band (another item cited) is not set by the ratings.
    && !(FINDING_FLOORS[question.key] && isNumber(qol[`${question.key}${config.sourceSuffix}`])
      && !Object.keys(config.folds?.[question.key]?.from ?? {}).some((old) => qol[old] !== undefined && qol[old] !== null && qol[old] !== '')
      && qol[`${question.key}${config.sourceSuffix}`] !== numberSourceOf(config, 'qualityOfLife', qol, band![1][0])))
  const followsRating = bySentiment || bySubRatings
  // Built from the answers as given, before the rules code applies (an industry with recognised harms overrides the
  // impact answers: "what if its area were education?" starts from what the model answered); a level a rating sets, without
  // that rating.
  let base = bySentiment ? withAnswer(given, 'qualityOfLife', config.reviewRating, null) : given
  if (bySubRatings) {
    for (const key of band![1]) base = withAnswer(base, 'qualityOfLife', key, null)
    // Each option is a level the employer's sub-ratings could set: the cap on unrated levels (unratedCaps) doesn't apply.
    base = withAnswer(base, 'qualityOfLife', RATED_VARIANT, true)
  }
  const variant = (value: string) => {
    const someAnswers = withAnswer(base, owner, question.key, value === config.unknown ? null : value)
    // "No legal matters found" leaves no status, pattern or recency behind (as an uncited legal claim resets them).
    return question.key === config.uncitedLegalKey && value === question.fallback ? { ...someAnswers, [owner]: { ...someAnswers[owner], ...config.legalReset } } : someAnswers
  }
  return { followsRating, ...(followsRating ? { setBy: bySentiment ? 'rating' as const : 'subRatings' as const } : {}), variants: values.map((value) => ({ value, answers: variant(value) })) }
}

/** A score split into the starting score and each question's share (see ScoreExplanation), with what the rules did. */
interface ScoreShares {
  start: number
  final: number
  /** What a floor adds (the score less the score before the floor). */
  floorLift: number
  /** What the re-balance adds (scorecard v10, 2026-10-06): the score less the score before it, when it lifts. */
  rebalanceLift: number
  /**
   * Where the re-balance lowers a score (8.46.0's quantile knots compress Impact's top), the start, every share and the
   * floor's lift are scaled by the score over the score before it, so they add up to the score with nothing negative and
   * each answer keeps its order; otherwise 1.
   */
  displayScale: number
  /** The score before the re-balance. */
  raw: number
  /** Score points per fitted point above the lowest answers: a question's share is its points above its lowest answer times this. */
  rate: number
  /** The fitted points above every question's lowest answer, and the fitted points with every question at its lowest. */
  total: number
  lowPoints: number
  /** Each group's fitted points now, and with its lowest answer (the rest as they are). */
  now: Map<string, number>
  lowest: Map<string, number>
  after: AfterAnswers
  /** The soft ceiling bent the score. */
  bent: boolean
  /** Weighing for size gave this score points. */
  weighed: boolean
}

/**
 * The starting score and the shares: each question's fitted points above its lowest answer (the rest of the answers as
 * they are); the starting score is what the score's rules give with every question at its lowest (its fitted points
 * less all those), and the rest of the score is shared out in proportion. The rules only ever raise a score as its
 * points rise, so no share is negative, and the shares add up to the score exactly.
 */
function scoreShares(config: ScorecardConfig, answers: ScorecardAnswers, score: ScoreName, temper: SizeTemper, given: ScorecardAnswers = answers): ScoreShares {
  const { intercept, weights, features: names } = config.points[score]
  const x = features(config, answers, score, temper)
  const points = intercept + x.reduce((sum, value, i) => sum + value * weights[i], 0) + clusterRestore(config, score, x, answers)
  const after = afterAnswers(config, answers, score, temper)
  const { value: final, raw, unfloored, bent } = after.apply(points)
  const now = groupPoints(config, answers, score)
  const lowest = new Map<string, number>()
  const low = (group: string, value: number | undefined) => lowest.set(group, Math.min(lowest.get(group) ?? Infinity, value ?? 0))
  for (const { owner, question } of questionsFor(config, score)) {
    if (unfitted(question)) continue
    // A badge question's lowest is its Baseline: an answer that hides the employer isn't one, unless it is this employer's.
    const hides = BADGE_QUESTIONS[question.key]?.hides ?? []
    for (const variant of questionVariants(config, answers, owner, question, given).variants) {
      if (hides.includes(variant.value) && answers[owner]?.[question.key] !== variant.value) continue
      low(question.key, groupPoints(config, variant.answers, score).get(question.key))
    }
  }
  // A rating's or share's lowest is its bottom (a share above 0%: 0% counts as not found) or not found.
  for (const { key, scale } of config.numbers[score] ?? []) {
    for (const value of [scale === 5 ? 1 : 1e-9, scale, null]) low(key, groupPoints(config, withAnswer(answers, score, key, value), score).get(key))
  }
  // A list item or tag counts on its own: at its lowest when found if it takes points, absent if it adds them.
  names.forEach((name, i) => {
    const group = featureGroup(name)
    if (group === 'tags' || name.includes(':')) lowest.set(group, (lowest.get(group) ?? 0) + Math.min(0, weights[i]))
  })
  let total = 0
  for (const [group, value] of now) total += Math.max(0, value - (lowest.get(group) ?? value))
  // A floor isn't part of the start or the shares: it adds its own line.
  const start = after.apply(points - total).unfloored
  const rate = total > 0 ? Math.max(0, unfloored - start) / total : 0
  const untempered = features(config, answers, score)
  const weighed = config.stretch[score].factor * weights.reduce((sum, weight, i) => sum + weight * (x[i] - untempered[i]), 0) >= 0.05
  const displayScale = final < raw && raw > 0 ? final / raw : 1
  return {
    start: start * displayScale, final, floorLift: (raw - unfloored) * displayScale, rebalanceLift: Math.max(0, final - raw), displayScale, raw,
    rate: rate * displayScale, total, lowPoints: points - total, now, lowest, after, bent, weighed,
  }
}

/** A question's share: its fitted points with some answers, above its lowest answer, in score points. */
function shareOf(shares: ScoreShares, group: string, points: number | undefined): number {
  return shares.rate * Math.max(0, (points ?? 0) - (shares.lowest.get(group) ?? points ?? 0))
}

/** A rating's or share's level name ("Positive reviews found"), or the number itself when it has none. */
function numberLevel(config: ScorecardConfig, key: string, value: number): string {
  const levels = config.labels?.numbers[key]?.levels ?? []
  const level = [...levels].reverse().find(([atLeast]) => value >= atLeast)
  const scale = Object.values(config.numbers).flat().find((number) => number?.key === key)?.scale ?? 5
  return level?.[1] ?? (scale === 5 ? `${value} / 5` : `${value}%`)
}

/**
 * The levels a full-credit bonus starts below, by name: "Baseline", "Solid culture", "Until Respect and inclusion is
 * earned"; a second condition in brackets ("No top-tier legal matters found (Timing of Public Notes: Baseline /
 * Established Track Record)").
 */
function levelWords(config: ScorecardConfig, condition: Condition): string {
  const labels = config.labels
  const parts = Object.entries(condition).map(([key, wanted]) => {
    const list = labels?.lists[key]
    if (list) return `Until ${wanted.map((item) => list.items[item] ?? humanize(item)).join(' / ')} is earned`
    return wanted.map((value) => questionMedalName(config, key, value)).join(' / ')
  })
  const [first, ...rest] = Object.keys(condition)
  return rest.length === 0 ? parts[0] : `${parts[0]} (${rest.map((key, i) => `${answerLabel(config, key)}: ${parts[i + 1]}`).join('; ')})`
}

/**
 * Questions whose good answers are badges, not a ladder of medals (the owner's ask, 2026-10-06: "Area of Impact should turn
 * into a list of badges (awarding working in positive impact areas) rather than level based medals; remove bronze, that's
 * now the baseline"): its ordinary answer is the Baseline, each positive area a badge, and the answers that hide the
 * employer (RedFlagHiding.ts) aren't offered in the tray (an employer that has one is hidden on the live site).
 */
export const BADGE_QUESTIONS: Record<string, { baseline: string; hides: readonly string[] }> = {
  impact_area: { baseline: 'ordinary_commercial', hides: ['harmful_industry', 'harmful_ties'] },
}

/** A half-step medal's name ("Silver 2") for a medal question's answer, else undefined (the medal's own name). */
function stepTitle(config: ScorecardConfig, key: string, value: unknown): string | undefined {
  const level = config.medals ? medalQuestion(config.medals, key)?.levels.find((candidate) => candidate.name === value) : undefined
  return level?.step ? levelMedalName(level) : undefined
}

/** A badge's few words: "Signals of impact in education found in web search" -> "Impact in education". */
export function badgeName(descriptor: string): string {
  const words = descriptor.replace(/^signals of /i, '').replace(/ (?:identified in public web research|found in web search).*$/i, '').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** The medals, lowest first: an answer's is its rank among its question's levels by what they earn. */
// Titanium (8.33.0, the owner's ask): a sixth medal above Platinum, so a question's sixth level isn't a second Platinum.
// Diamond (9.90.0, the owner, 2026-10-20: "add more medals for even more emissions"): a seventh, held only by the figure-set
// medals' verified top level (python/medal_steps.py); a medal by rank or share still stops at Titanium (RANKED_TOP).
export const MEDALS = ['Baseline', 'Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium', 'Diamond']
const RANKED_TOP = 5

/** A medal level's name in the tray: its medal, and a half-step's number (9.90.0: "Silver 2"; a plain metal of a stepped question is its step 1). */
export function levelMedalName(level: { medal: number; step?: number }): string {
  return level.step ? `${MEDALS[level.medal]} ${level.step}` : MEDALS[level.medal]
}

/** A question answer's medal (MEDALS index), or none: not covered, or a question that earns nothing (organisation size). */
function medalOf(config: ScorecardConfig, owner: ScoreName, question: Question, value: unknown): number | undefined {
  if (question.kind === 'context') return undefined
  if (question.kind === 'medal') {
    const level = config.medals ? medalQuestion(config.medals, question.key)?.levels.find((candidate) => candidate.name === value) : undefined
    return level?.medal ?? (value === undefined || value === null || value === config.unknown ? 0 : undefined)
  }
  if (value === undefined || value === null || value === config.unknown || question.key === config.sizeTemper?.question) return undefined
  // A badge question: its ordinary answer is the Baseline; a positive answer is a badge, not a medal.
  const badges = BADGE_QUESTIONS[question.key]
  if (badges) return value === badges.baseline ? 0 : undefined
  const { features: names, weights } = config.points[owner]
  const raw = (level: string) => (question.kind === 'category' ? weights[names.indexOf(`${question.key}=${level}`)] ?? 0 : levelOf(question, level)?.goodness ?? 0)
  const worth = (level: string) => Math.round(raw(level) * 1e6) / 1e6
  const ranks = [...new Set(question.levels.map((level) => worth(level.name)))].sort((a, b) => a - b)
  // Every level earns the same (impact area: its points are all 0; it counts only through the floor): no medals.
  if (ranks.length < 2) return undefined
  const rank = ranks.indexOf(worth(String(value)))
  return rank < 0 ? undefined : Math.min(rank, RANKED_TOP)
}

/** A rating's or share's medal: its tier among the number's levels (Baseline below the first). */
function numberMedal(config: ScorecardConfig, key: string, value: number): number {
  const levels = config.labels?.numbers[key]?.levels ?? []
  let medal = 0
  levels.forEach(([atLeast], i) => { if (value >= atLeast) medal = i })
  return Math.min(medal, RANKED_TOP)
}

/** "Silver · No major legal matters found"; Baseline alone; the descriptor alone without a medal. */
function medalWords(medal: number | undefined, descriptor: string, title?: string): string {
  return medal === undefined ? descriptor : medal === 0 ? MEDALS[0] : `${title ?? MEDALS[medal]} · ${descriptor}`
}

/** Two wordings alike but for case and end punctuation. */
function sameWords(a: string, b: string): boolean {
  const plain = (text: string) => text.trim().toLowerCase().replace(/[.;:,]+$/, '')
  return plain(a) === plain(b)
}

/** "a top credit rating" -> "A top credit rating." (the rubric writes its definitions in lower case, unpunctuated). */
function sentenceCase(text: string): string {
  const body = text.charAt(0).toUpperCase() + text.slice(1)
  return /[.!?)]$/.test(body) ? body : `${body}.`
}

/** A question answer's medal name by the question's key (its descriptor when it has no medal). */
function questionMedalName(config: ScorecardConfig, key: string, value: string): string {
  const owner = ownerOf(config, key)
  const question = owner ? config.questions[owner].find((q) => q.key === key) : undefined
  const medal = owner && question ? medalOf(config, owner, question, value) : undefined
  return medal === undefined ? config.labels?.questions[key]?.names?.[value] ?? levelName(value) : MEDALS[medal]
}

/** A question's, list's or number's name in the tray. */
function answerLabel(config: ScorecardConfig, key: string): string {
  const labels = config.labels
  return labels?.questions[key]?.label ?? labels?.lists[key]?.label ?? labels?.numbers[key]?.label ?? humanize(key)
}

/** "A", "A and B", "A, B and C". */
function listWords(items: string[]): string {
  return items.length <= 1 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`
}

/** The rules that shaped a score, in words (no numbers taken away). */
function shareNotes(config: ScorecardConfig, score: ScoreName, shares: ScoreShares, temper: SizeTemper): string[] {
  const notes: string[] = []
  const share = wholePercent(temper.t)
  const staff = SIZE_WORDS[temper.size] ?? config.labels?.questions[config.sizeTemper?.question ?? '']?.levels[temper.size] ?? temper.size
  if (shares.weighed) {
    notes.push(`Weighed for size (${staff} staff): its answers on its legal, regulatory and public record earn more, as larger employers draw more of these whatever their conduct`)
  }
  if (score === 'audit' && temper.g !== 1 && config.gravity) {
    // 2026-10-17: the kind of matter only, never a verdict ("a matter of the gravest kind" before), and never "undefined".
    const kind = SERIOUSNESS_WORDS[temper.gravity] ?? 'its legal record'
    notes.push(`Seriousness: answers on ${kind} weigh ${wholePercent(temper.g)} as much as other answers on its record`)
  }
  if (shares.bent) {
    notes.push(config.ceilingTop?.[score] !== undefined
      ? `Soft ceiling: above ${config.ceilingKnee}, shares grow more slowly, reaching 100 with the best answers the scorecard allows`
      : `Soft ceiling: above ${config.ceilingKnee}, shares grow more slowly, so only 100 is out of reach`)
  }
  const trust = config.trustAt[score]
  if (trust !== undefined && shares.after.known !== undefined && shares.after.known < trust) {
    notes.push(`Limited information (${wholePercent(shares.after.known)} of its questions answered): the score is drawn toward ${config.neutral[score] ?? 50}`)
  }
  if (shares.after.matched.length > 0) {
    const questions = [...new Set(shares.after.matched.flatMap((condition) => Object.keys(condition).map((key) => answerLabel(config, key))))]
    notes.push(`Full-credit bonus: ${wholePercent(1 - shares.after.take)} of everything above ${config.scoreFloor} unlocked so far`
      + (shares.after.weighed ? ` (weighed at ${share} for its size)` : '') + `; higher levels in ${listWords(questions)} unlock up to 100%`)
  }
  return notes
}

/** The floor line's words: a floor rule's when one lifted the score, else the range's bottom (8.27.0). */
function floorLabel(config: ScorecardConfig, shares: ScoreShares): string {
  const ruleFloor = shares.after.floors.length > 0 ? Math.max(...shares.after.floors) : -Infinity
  if (ruleFloor >= shares.raw - 1e-9) return `Floor: an employer with no significant social or environmental cost reported scores at least ${ruleFloor}`
  return `Floor: every score is at least ${config.scoreRange?.[0] ?? config.scoreFloor}`
}

/** The re-balance's line in the breakdown (scorecard v10). */
const REBALANCE_LABEL = 'Re-balanced: the three scores share one scale, so an employer at a given rank shows the same number in each (the order is kept)'

/** One score's breakdown, and the shares behind it (for the tray). */
function explainScore(config: ScorecardConfig, answers: ScorecardAnswers, score: ScoreName, temper: SizeTemper, evidence?: EvidenceSource[], checked?: Record<string, number>, given: ScorecardAnswers = answers):
  { explanation: ScoreExplanation; shares: ScoreShares } {
  const shares = scoreShares(config, answers, score, temper, given)
  const steps = [...shares.now.entries()].map(([key, points]) => {
    const step = answerStep(config, score, answers, key, shareOf(shares, key, points))
    const sources = step.known ? answerSources(config, score, answers, key, evidence) : []
    const note = checkedNote(config, score, answers, key, step.known, checked)
    return { ...step, ...(sources.length > 0 ? { sources } : {}), ...(note ? { checked: note } : {}) }
  })
  // v11: the medal questions' points, after the fitted score (within its range: scaled down where the top cuts them).
  const side = config.medals ? medalSteps(config, score, answers, evidence, checked) : []
  const sideTotal = side.reduce((sum, step) => sum + step.points, 0)
  const final = config.medals ? withSidePoints(config, shares.final, sideTotal) : shares.final
  if (sideTotal > 0 && final - shares.final < sideTotal) for (const step of side) step.points *= (final - shares.final) / sideTotal
  const all = [...steps, ...side]
  const scoreSources = all.flatMap((s) => s.sources ?? []).filter((source, i, every) => every.findIndex((other) => other.n === source.n) === i)
    .sort((a, b) => a.n - b.n)
  return {
    explanation: {
      base: shares.start, answers: all,
      added: [
        ...(shares.floorLift > 0 ? [{ label: floorLabel(config, shares), points: shares.floorLift }] : []),
        ...(shares.rebalanceLift > 1e-9 ? [{ label: REBALANCE_LABEL, points: shares.rebalanceLift }] : []),
      ],
      notes: shareNotes(config, score, shares, temper), final, ...(scoreSources.length > 0 ? { sources: scoreSources } : {}),
    },
    shares,
  }
}

/** v11: a medal question's step: its medal and what it took (as it counts), its points, its sources and the counted fact. */
function medalStep(config: ScorecardConfig, owner: ScoreName, answers: ScorecardAnswers, key: string, level: MedalLevel, points: number,
  evidence?: EvidenceSource[], checked?: Record<string, number>): ScoreAnswerStep {
  const wording = config.labels?.questions[key]
  const found = level.name !== config.medals?.noneFound
  // A capped medal (Reach above its categories' best) cites nothing of its own at the level it counts at.
  const answered = answers[owner]?.[key] === level.name
  const sources = found && answered ? answerSources(config, owner, answers, key, evidence) : []
  const note = found ? undefined : checkedNote(config, owner, answers, key, true, checked)
  const fact = found && answered && typeof answers[owner]?.[`${key}_fact`] === 'string' ? String(answers[owner][`${key}_fact`]).trim() : ''
  return {
    key, label: wording?.label ?? humanize(key), ask: wording?.ask ?? '', known: true, points,
    answer: medalWords(level.medal, wording?.names?.[level.name] || levelName(level.name), levelMedalName(level)),
    ...(sources.length > 0 ? { sources } : {}), ...(note ? { checked: note } : {}), ...(fact ? { fact } : {}),
  }
}

/** v11: the steps of a score's medal questions (Org Health's and Quality of Life's new categories): each earns its points. */
function medalSteps(config: ScorecardConfig, owner: ScoreName, answers: ScorecardAnswers, evidence?: EvidenceSource[], checked?: Record<string, number>): ScoreAnswerStep[] {
  const counted = countedLevels(config.medals!, answers)
  return config.medals!.questions.filter((question) => question.owner === owner)
    .map((question) => medalStep(config, owner, answers, question.key, counted.get(question.key)!, counted.get(question.key)!.points, evidence, checked))
}

/** v11: an Impact answer's points as they count with these answers: its share in medalExplanation (a harmful business's take
 * or the range's top scales the shares down, and so does a lowering re-balance). */
function impactShareWith(config: ScorecardConfig, answers: ScorecardAnswers, key: string): number {
  const { shares, final: raw } = medalShares(config.medals!, answers)
  const final = rebalanced(config, 'impact', raw)
  const scale = final < raw && raw > 0 ? final / raw : 1
  return (shares.find((share) => share.key === key)?.points ?? 0) * scale
}

/**
 * v11's Impact as a sum (MedalScorecard.ts medalShares): the start (base with each question's lowest level, Safety's and the
 * environment's below nothing found), each answer's points over its lowest, and a floor line below the range.
 */
function medalExplanation(config: ScorecardConfig, answers: ScorecardAnswers, evidence?: EvidenceSource[], checked?: Record<string, number>): ScoreExplanation {
  const medals = config.medals!
  const { start: rawStart, shares, floor: rawFloor, final: raw } = medalShares(medals, answers)
  // The re-balance (when fitted for Impact): a lift is a line of its own; a lowering scales the start, shares and floor.
  const final = rebalanced(config, 'impact', raw)
  const scale = final < raw && raw > 0 ? final / raw : 1
  const start = rawStart * scale
  const floor = rawFloor * scale
  const steps = shares.map(({ key, level, points }) => medalStep(config, 'impact', answers, key, level, points * scale, evidence, checked))
  const notes: string[] = []
  const harmful = harmfulLevel(medals, answers)
  if (harmful) notes.push(`Line of business (${HARMFUL_SHOWN[harmful] ?? levelName(harmful).toLowerCase()}): its Impact medals don't count, and the live site doesn't show it`)
  const counted = countedLevels(medals, answers)
  for (const key of Object.keys(medals.capped)) {
    const answered = medalQuestion(medals, key)?.levels.find((level) => level.name === answers.impact?.[key])
    if (answered && answered.medal > counted.get(key)!.medal) {
      notes.push(`${answerLabel(config, key)} counts no higher than the best medal of the categories whose work it measures (${MEDALS[counted.get(key)!.medal]})`)
    }
  }
  const sources = steps.flatMap((step) => step.sources ?? []).filter((source, i, all) => all.findIndex((other) => other.n === source.n) === i)
    .sort((a, b) => a.n - b.n)
  return {
    base: start, answers: steps,
    added: [
      ...(floor > 0 ? [{ label: `Floor: every score is at least ${medals.range[0]}`, points: floor }] : []),
      ...(final > raw + 1e-9 ? [{ label: REBALANCE_LABEL, points: final - raw }] : []),
    ],
    notes, final, ...(sources.length > 0 ? { sources } : {}),
  }
}

/**
 * How each score came from the scorecard, as a sum (ScoreExplanation): the starting score, each question's share,
 * then what a floor adds. The steps add up to the score exactly, and none is negative.
 */
export function explainScorecard(given: ScorecardConfig, gatedAnswers: ScorecardAnswers, evidence?: EvidenceSource[], checked?: Record<string, number>): Record<ScoreName, ScoreExplanation> {
  const config = configFor(given, gatedAnswers)
  const answers = normalizeAnswers(config, gatedAnswers)
  const temper = sizeTempered(config, answers)
  const out = {} as Record<ScoreName, ScoreExplanation>
  for (const score of SCORE_NAMES) {
    out[score] = config.medals && score === 'impact' ? medalExplanation(config, answers, evidence, checked)
      : explainScore(config, answers, score, temper, evidence, checked, gatedAnswers).explanation
    if (config.layer) out[score] = layeredExplanation(config, gatedAnswers, score, out[score], evidence)
  }
  return out
}

// ── 9.18.0: the layer in the tray (ScoreLayer.ts) ────────────────────────────────────────────────────────────────────────
const LAYER_NOTE = 'Fitted to readers\' grades: 65 is an ordinary employer, 75-90 a clearly good one. Each answer earns what the grades give it; '
  + 'the scorecard\'s own points count in proportion'
const CARE_KEY = 'care_owners'
/** Questions whose levels are neither better nor worse, shown without medals (9.101.1; order_guard.UNORDERED's size). */
const UNRANKED = new Set(['organisation_size'])
/**
 * The medal questions whose levels the layer re-weighs out of their old order (ownership in Org Health; the type of organisation
 * in Impact has its own, typeTiers): their medals are re-tiered by what each level earns now, so a higher medal never earns
 * less (ScoringLock.test.ts).
 */
const RETIERED: Partial<Record<ScoreName, string>> = { audit: 'ownership_structure' }

/** What a re-tiered question's level earns with the layer, from the config alone (its medal's points scaled, its table points). */
function retieredPoints(config: ScorecardConfig, score: ScoreName, key: string, value: string, answers?: ScorecardAnswers): number {
  const layer = config.layer!
  const medalled = config.medals ? medalQuestion(config.medals, key) : undefined
  const lowestMedal = medalled ? Math.min(...medalled.levels.map((level) => level.points)) : 0
  const own = (medalled?.levels.find((level) => level.name === value)?.points ?? lowestMedal) - lowestMedal
  const table = layerQuestions(layer, score, answers).get(key)
  const tablePart = table ? tablePoints(table.rows, value) - lowestPoints(table.rows, table.values) : 0
  return layer.scores[score].scale * own + tablePart
}

/** A re-tiered level's medal: its share of the question's best in as many tiers as the question had (Baseline at 0). */
function retieredMedal(config: ScorecardConfig, score: ScoreName, key: string, value: string, answers?: ScorecardAnswers): number {
  const medalled = config.medals ? medalQuestion(config.medals, key) : undefined
  if (!medalled) return 0
  const tiers = Math.max(1, ...medalled.levels.map((level) => level.medal))
  const top = Math.max(0, ...medalled.levels.map((level) => retieredPoints(config, score, key, level.name, answers)))
  const points = retieredPoints(config, score, key, value, answers)
  return points <= 1e-9 || top <= 1e-9 ? 0 : Math.min(tiers, Math.max(1, Math.ceil(points / top * tiers - 1e-9)))
}

function layerWording(config: ScorecardConfig, key: string): { label: string; ask: string; names: Record<string, string>; details?: Record<string, string>; askedOf?: string; medals?: Record<string, number> } {
  const own = config.layer?.labels?.questions[key]
  if (own) return own
  const wording = config.labels?.questions[key]
  return { label: wording?.label ?? humanize(key), ask: wording?.ask ?? '', names: wording?.names ?? {}, details: wording?.levels }
}

/** A new step's cited items: the answer's own `_source`, or for a band of the staff's ratings the rating's. */
function layerSources(row: LayerRow, gatedAnswers: ScorecardAnswers, evidence?: EvidenceSource[]): CitedSource[] {
  if (!evidence || evidence.length === 0 || !row.part || !row.field) return []
  return citedSources([gatedAnswers?.[row.part]?.[`${row.field}_source`]], evidence)
}

/** A table question's step (or row option's words): its medal by its share of the question's best, and its level's name. */
function layerAnswer(config: ScorecardConfig, key: string, rows: LayerRow[], values: string[], value: string): { medal: number | undefined; name: string } {
  const wording = layerWording(config, key)
  const low = lowestPoints(rows, values)
  // (A level whose medal is fixed is left out of the best, so adding it moves no other level's medal.)
  const top = Math.max(0, ...values.filter((v) => !NOT_ASKED.has(v) && typeof wording.medals?.[v] !== 'number').map((v) => tablePoints(rows, v) - low))
  const name = wording.names[value] ?? levelName(value)
  if (value === 'unknown') return { medal: undefined, name: config.labels?.unknown ?? 'Not covered in the research' }
  // 9.75.0: a level whose medal its labels fix (product_purpose's Titanium); shares cap at Gold.
  const fixed = wording.medals?.[value]
  return { medal: typeof fixed === 'number' && tablePoints(rows, value) - low > 1e-9 ? fixed : shareMedal(tablePoints(rows, value) - low, top), name }
}

/** A score's breakdown with the layer: shares scaled, each table question's points added, new steps, the start (ScoreLayer.ts). */
function layeredExplanation(config: ScorecardConfig, given: ScorecardAnswers, score: ScoreName, ex: ScoreExplanation, evidence?: EvidenceSource[]): ScoreExplanation {
  return layeredSteps(config, given, score, ex, evidence).explanation
}

/**
 * The layered breakdown and the factor its steps were scaled by (above 100, or below a start under 0, the shares come down in
 * proportion): 9.101.1, the tray's other answers are scaled by the same factor, so a level's points stay comparable with the
 * employer's own (a level showing more points than the chosen one, and a lower medal, had been the unscaled table's).
 */
function layeredSteps(config: ScorecardConfig, given: ScorecardAnswers, score: ScoreName, ex: ScoreExplanation, evidence?: EvidenceSource[]): { explanation: ScoreExplanation; stepScale: number } {
  const layer = config.layer!
  const gatedAnswers = layerAnswersOf(config, given)
  const part = layer.scores[score]
  const { intercept, scale } = layerAffine(layer, score, gatedAnswers)   // 9.91.0: the type's own, where it has them
  let start = intercept + scale * ex.base
  const steps: ScoreAnswerStep[] = ex.answers.map((step) => ({ ...step, points: scale * step.points }))
  const at = new Map(steps.map((step, i) => [step.key, i]))
  for (const [key, { rows, values }] of layerQuestions(layer, score, gatedAnswers)) {
    const value = layerValue(rows[0], gatedAnswers)
    const low = questionLow(rows, values, gatedAnswers)
    // 9.100.1: each row read for itself, as fittedScore does (a band typed for this kind of employer can have edges of its own,
    // so the first row's band is not every row's).
    const earned = rows.reduce((sum, row) => sum + (row.levels.includes(layerValue(row, gatedAnswers)) ? row.points : 0), 0) - low
    start += low
    const i = at.get(key)
    if (i !== undefined) {
      steps[i].points += earned
      if (RETIERED[score] === key && config.medals) {
        const level = String(gatedAnswers?.[score]?.[key] ?? config.medals.noneFound)
        const wording = config.labels?.questions[key]
        steps[i].answer = medalWords(retieredMedal(config, score, key, level, gatedAnswers), wording?.names?.[level] || levelName(level))
      }
    } else if (NOT_ASKED.has(value) || !layer.labels?.questions[key]) {
      // Not asked of this kind of employer, or an answer the tray doesn't show (a hidden question, one not given): into the start.
      start += earned
    } else {
      const { medal, name } = layerAnswer(config, key, rows, values, value)
      const wording = layerWording(config, key)
      const sources = layerSources(rows[0], gatedAnswers, evidence)
      steps.push({ key, label: wording.label, ask: wording.ask, answer: medalWords(medal, name), known: value !== 'unknown', points: earned,
        ...(sources.length > 0 ? { sources } : {}) })
    }
  }
  if (score === layer.overall.carriedBy) {
    const factor = layer.overall.factor
    const points = overallPoints(layer, gatedAnswers)
    const typeLow = Math.min(0, ...Object.values(layer.overall.typePoints))
    const cellLow = Math.min(0, ...Object.values(layer.overall.cellPoints))
    start += factor * (typeLow + cellLow + points.harmful)
    const typeEarned = factor * (points.type - typeLow)
    const i = at.get('organisation_type')
    if (i !== undefined) steps[i].points += typeEarned
    else start += typeEarned
    const cell = careCell(layer, gatedAnswers)
    const cellEarned = factor * (points.cell - cellLow)
    if (cell === 'other') start += cellEarned
    else {
      const wording = layerWording(config, CARE_KEY)
      const cells = Object.keys(layer.overall.cellPoints).filter((c) => c !== 'other')
      const top = Math.max(0, ...cells.map((c) => factor * ((layer.overall.cellPoints[c] ?? 0) - cellLow)))
      steps.push({ key: CARE_KEY, label: wording.label, ask: wording.ask, answer: medalWords(shareMedal(cellEarned, top), wording.names[cell] ?? cell),
        known: true, points: cellEarned })
    }
  }
  // 9.20.0: a clean record (ScoreLayer.handClean; any writer's since 9.101.0) is in the start; the tray says so.
  const handCleanPoints = part.rows.filter((row) => row.derived === 'handClean').reduce((sum, row) => sum + tablePoints([row], layerValue(row, gatedAnswers)), 0)
  const handNote: string[] = handCleanPoints > 1e-9 ? [`Nothing found against it in the research (no legal matter, worker-protection finding or harm to the people it serves): ${handCleanPoints.toFixed(1)} points in the start, as readers grade such a record`] : []
  // 9.110.0: a record whose findings are all routine (ScoreLayer.routineRecord) is in the start too; the tray says so.
  const routinePoints = part.rows.filter((row) => row.derived === 'routineRecord').reduce((sum, row) => sum + tablePoints([row], layerValue(row, gatedAnswers)), 0)
  if (routinePoints > 1e-9) handNote.push(`Only routine findings in the research (a minor legal matter, a minor worker-protection finding or an isolated harm, nothing more serious): ${routinePoints.toFixed(1)} points in the start, as readers grade such a record in this kind of employer; a clean record earns more`)
  const added = ex.added.map((line) => ({ ...line, points: scale * line.points }))
  // 9.76.0: a matter several finding questions cite counts once (ScoreLayer.destackGroups); each question's row keeps its own
  // points, and what the matter's other questions cost is added back on a line of its own, so the breakdown still adds up.
  for (const group of destackGroups({ rows: typeRows(part, gatedAnswers) }, gatedAnswers)) {
    const named = (field: string) => config.labels?.questions[field]?.label ?? humanize(field)
    const others = group.fields.filter((field) => field !== group.kept).map(named)
    added.push({ label: `Counted once, with item ${group.item}: one matter, counted under ${named(group.kept)} and not again under ${others.join(' and ')}`, points: group.points })
  }
  const shares = steps.reduce((sum, step) => sum + step.points, 0) + added.reduce((sum, line) => sum + line.points, 0)
  let total = start + shares
  // Within 0-100: above 100 the shares come down in proportion (what lies above the top counts for nothing); below 0, the start.
  if (total > 100 && shares > 0) {
    const kept = Math.max(0, 100 - start) / shares
    for (const step of steps) step.points *= Math.min(1, kept)
    for (const line of added) line.points *= Math.min(1, kept)
    total = start + Math.min(1, kept) * shares
  }
  // A start below 0 (a harmful business's points): what it takes comes out of the shares instead, as Impact's medals do.
  const final = Math.min(100, Math.max(0, total))
  let stepScale = total > 100 && shares > 0 ? Math.min(1, Math.max(0, 100 - start) / shares) : 1
  if (start < 0) {
    const all = steps.reduce((sum, step) => sum + step.points, 0) + added.reduce((sum, line) => sum + line.points, 0)
    const kept = all > 0 ? final / all : 0
    for (const step of steps) step.points *= kept
    for (const line of added) line.points *= kept
    stepScale *= kept
    start = 0
  }
  const shownAdded = added.filter((line) => line.points > 1e-9)
  const typeAt = score === layer.overall.carriedBy ? at.get('organisation_type') : undefined
  if (typeAt !== undefined && config.medals) {
    const now = countedLevels(config.medals, normalizeAnswers(config, given)).get('organisation_type')?.name ?? config.medals.noneFound
    const tier = typeTiers(config, given, steps[typeAt].points, final).get(now)
    if (tier) steps[typeAt].answer = medalWords(tier.medal, config.labels?.questions.organisation_type?.names?.[now] || levelName(now))
  }
  const sources = steps.flatMap((step) => step.sources ?? []).filter((source, i, all) => all.findIndex((other) => other.n === source.n) === i)
    .sort((a, b) => a.n - b.n)
  return { explanation: { base: start, answers: steps, added: shownAdded, notes: [LAYER_NOTE, ...handNote, ...ex.notes], final, ...(sources.length > 0 ? { sources } : {}) }, stepScale }
}

/**
 * The type of organisation in Impact with the layer: a type also brings its care cell (a care or education provider's owners)
 * and, for a staffing firm, the staffing bands, so each type earns in proportion to how far its score with it is above the
 * lowest-scoring type's (this employer's own type its share in the breakdown), and its medal is that share of the best's, in
 * as many tiers as the question has. The breakdown and the matrix both read it.
 */
function typeTiers(config: ScorecardConfig, given: ScorecardAnswers, chosenShare: number, final: number): Map<string, { score: number; earned: number; medal: number }> {
  const question = config.medals ? medalQuestion(config.medals, 'organisation_type') : undefined
  const out = new Map<string, { score: number; earned: number; medal: number }>()
  if (!question) return out
  // The type as it counts (a harmful business's medals as nothing found; no answer, nothing found): the matrix's chosen level.
  const now = countedLevels(config.medals!, normalizeAnswers(config, given)).get('organisation_type')?.name ?? config.medals!.noneFound
  const scores = new Map(question.levels.map((level) => [level.name,
    level.name === now ? final : scoreScorecard(config, withAnswer(given, 'impact', 'organisation_type', level.name)).impact]))
  if (!scores.has(now)) scores.set(now, final)
  const lowest = Math.min(...scores.values())
  const unit = final - lowest > 1e-9 ? chosenShare / (final - lowest) : 1
  const earned = new Map([...scores].map(([name, value]) => [name, name === now ? chosenShare : Math.max(0, (value - lowest) * unit)]))
  const top = Math.max(0, ...earned.values())
  const tiers = Math.max(1, ...question.levels.map((level) => level.medal))
  for (const [name, value] of scores) {
    const e = earned.get(name)!
    out.set(name, { score: value, earned: e, medal: e <= 1e-9 || top <= 1e-9 ? 0 : Math.min(tiers, Math.max(1, Math.ceil(e / top * tiers - 1e-9))) })
  }
  return out
}

/**
 * A medal row's points in medal order: a higher medal earns at least what a lower one does. At the top of a score's range a
 * better level can't add points, and the chosen level's share is cut there while another's is reckoned on its own (Denver
 * Health's Essential Needs, Wellesley College's Executive Pay, once their types counted): a higher medal than the chosen then
 * shows the chosen's share, a lower one no more than it. The scores each option shows stay as they are.
 */
function medalOrdered(options: ScorecardMatrixOption[]): ScorecardMatrixOption[] {
  const chosen = options.find((option) => option.chosen && option.medal !== undefined)
  if (!chosen) return options
  const out = options.map((option) => ({ ...option }))
  const medalled = out.filter((option) => option.medal !== undefined && !option.chosen)
  const above = medalled.filter((option) => option.medal! > chosen.medal!).sort((a, b) => a.medal! - b.medal!)
  const below = medalled.filter((option) => option.medal! < chosen.medal!).sort((a, b) => b.medal! - a.medal!)
  let floor = chosen.points
  for (const option of above) floor = option.points = Math.max(option.points, floor)
  let ceiling = chosen.points
  for (const option of below) ceiling = option.points = Math.min(option.points, ceiling)
  return out
}

/** The sources an answer cites, for a row listed from the type tables: its `<field>_source` in whichever score's answers hold it. */
function typeTableSources(field: string | undefined, given: ScorecardAnswers, config: ScorecardConfig, evidence: EvidenceSource[] | undefined): { sources?: CitedSource[] } {
  if (!field || !evidence || evidence.length === 0) return {}
  for (const part of SCORE_NAMES) {
    const sources = citedSources([given?.[part]?.[`${field}${config.sourceSuffix}`]], evidence)
    if (sources.length > 0) return { sources }
  }
  return {}
}

/** A score's matrix with the layer: the breakdown's, each option's share and the chosen score as the layer gives them, new rows. */
function layeredMatrix(config: ScorecardConfig, given: ScorecardAnswers, score: ScoreName, matrix: ScorecardMatrix, evidence?: EvidenceSource[], full: ScorecardConfig = config): ScorecardMatrix {
  const layer = config.layer!
  const { explanation, stepScale } = layeredSteps(config, given, score, matrix, evidence)
  const gatedAnswers = layerAnswersOf(config, given)
  const scale = layerAffine(layer, score, gatedAnswers).scale   // 9.91.0: the type's own, where it has one
  const stepPoints = new Map(explanation.answers.map((step) => [step.key, step.points]))
  const twoField = whenFields(layer)   // 9.116.0: answers another row's `when` reads are scored again, as INTERACTING_FIELDS
  const questions = layerQuestions(layer, score, gatedAnswers)
  const carried = score === layer.overall.carriedBy
  const factor = layer.overall.factor
  const typeLow = Math.min(0, ...Object.values(layer.overall.typePoints))
  const rows: ScorecardMatrixRow[] = matrix.rows.map((row) => {
    const table = questions.get(row.key)
    const low = table ? questionLow(table.rows, table.values, gatedAnswers) : 0
    const options = row.options.map((option) => {
      let points = scale * option.points
      // A table question the breakdown shows no step for (its points are in the start) adds nothing here either.
      if (table && row.kind === 'choice' && stepPoints.has(row.key)) points += tablePoints(table.rows, option.value) - low
      if (carried && row.key === 'organisation_type') points += factor * ((layer.overall.typePoints[option.value] ?? 0) - typeLow)
      points *= stepScale
      const medal = RETIERED[score] === row.key && option.medal !== undefined ? retieredMedal(config, score, row.key, option.value, gatedAnswers) : option.medal
      return {
        // (A list's options show the score with the item toggled, the chosen ones too: left as they are.)
        ...option, points: option.chosen && row.kind !== 'list' ? stepPoints.get(row.key) ?? points : points,
        ...(option.chosen && option.score !== undefined && row.kind !== 'list' ? { score: explanation.final } : {}),
        ...(medal !== option.medal ? { medal, name: MEDALS[medal!],
          detail: medal === 0 ? BASELINE_WORDS : config.labels?.questions[row.key]?.names?.[option.value] || levelName(option.value) } : {}),
      }
    })
    if (carried && row.key === 'organisation_type') {
      const tiers = typeTiers(config, given, stepPoints.get(row.key) ?? 0, explanation.final)
      const typed = options.map((option) => {
        const tier = tiers.get(option.value)
        if (!tier) return option
        const name = config.labels?.questions.organisation_type?.names?.[option.value] || levelName(option.value)
        return { ...option, points: tier.earned, score: tier.score, medal: tier.medal, name: MEDALS[tier.medal], detail: tier.medal === 0 ? BASELINE_WORDS : name }
      }).sort((a, b) => (b.medal ?? -1) - (a.medal ?? -1) || b.points - a.points)
      return { ...row, options: typed, points: stepPoints.get(row.key) ?? 0 }
    }
    const reordered = RETIERED[score] === row.key ? [...options].sort((a, b) => (b.medal ?? -1) - (a.medal ?? -1) || b.points - a.points) : options
    return { ...row, options: row.kind === 'list' ? reordered : medalOrdered(reordered), points: stepPoints.get(row.key) ?? scale * row.points }
  })
  const have = new Set(rows.map((row) => row.key))
  const whatIf = (delta: number) => Math.min(100, Math.max(0, explanation.final + delta))
  const capped = explanation.final >= 100 - 1e-9 || explanation.final <= 1e-9
  // 9.101.0 (the owner, 2026-10-22: every employer of a type sees the same questions): the table questions listed are those of
  // the employer's type and those asked of every employer (`questions` holds only rows that count for its type: rowApplies),
  // whatever it answered. A question not asked of its type is not listed; one it left unanswered (`none`, `n/a`) is listed
  // with its "not covered" answer chosen, so the list never depends on what was answered.
  const notCovered = config.labels?.unknown ?? 'Not covered in the research'
  for (const [key, { rows: tableRows, values }] of questions) {
    if (have.has(key) || !layer.labels?.questions[key]) continue
    // A staffing firm's own rows: not asked of any other type (their n/a points are in the start).
    if (!isStaffing(gatedAnswers) && tableRows.every(staffingOnlyRow)) continue
    const value = layerValue(tableRows[0], gatedAnswers)
    const low = questionLow(tableRows, values, gatedAnswers)
    // What the employer's own answer earns in the table, each row read for itself (an unanswered question's rows read their own defaults).
    const ownPoints = tableRows.reduce((sum, row) => sum + (row.levels.includes(layerValue(row, gatedAnswers)) ? row.points : 0), 0)
    const scorecardQuestion = SCORE_NAMES.map((name) => config.questions[name].find((q) => q.key === tableRows[0].field)).find(Boolean)
    const layerVariant = (v: string) => {
      const part = tableRows[0].part!
      const ownLevel = scorecardQuestion ? scorecardQuestion.levels.some((level) => level.name === config.unknown) : true
      const some = withAnswer(given, part, tableRows[0].field!, v === config.unknown && !ownLevel ? null : v)
      return tableRows[0].field === config.uncitedLegalKey && v === scorecardQuestion?.fallback ? { ...some, [part]: { ...some[part], ...config.legalReset } } : some
    }
    const wording = layerWording(config, key)
    const unanswered = NOT_ASKED.has(value)
    const shown = [...values.filter((v) => !NOT_ASKED.has(v)), ...(values.includes(value) || unanswered ? [] : [value])]
      .sort((a, b) => tablePoints(tableRows, b) - tablePoints(tableRows, a))
    const options: ScorecardMatrixOption[] = shown.map((v) => {
      const { medal, name } = layerAnswer(config, key, tableRows, values, v)
      const chosen = v === value
      const detail = medal === undefined ? '' : medal > 0 ? name : BASELINE_WORDS
      return {
        value: v, name: medal === undefined ? name : MEDALS[medal], detail, ...(medal === undefined ? {} : { medal }),
        ...(medal && wording.details?.[v] && !sameWords(wording.details[v], name) ? { threshold: sentenceCase(wording.details[v]) } : {}),
        points: chosen ? stepPoints.get(key) ?? 0 : stepScale * (tablePoints(tableRows, v) - low),
        // Another level's score where one answer sets it (a level read by hand, the venture round); a band follows a number, so it shows none.
        // 9.76.0: at the top or bottom of the range the shift is not linear (what lies past 100 counts for nothing): scored again.
        // 9.101.1: so is an answer that moves more than its own rows (one matter counted once, the clean record: INTERACTING_FIELDS);
        // every other level adds its table's shift, which, now that a question's typed rows are in its table, is its whole effect.
        // A scorecard question (its base reads it too: an employer's size, the legal record) is always scored again, as the
        // breakdown's own rows are: "not covered" is no answer, and no legal matter clears the status and pattern with it.
        ...(chosen ? { score: explanation.final } : tableRows[0].derived ? {} : { score: capped || INTERACTING_FIELDS.has(tableRows[0].field!) || twoField.has(tableRows[0].field!) || scorecardQuestion
          ? scoreScorecard(full, layerVariant(v))[score]   // the whole config: another size is scored with its own size's parts
          : whatIf(tablePoints(tableRows, v) - ownPoints) }),
        chosen,
        // 2026-11-03 (the owner: Thorn's "What its product is for" showed no citation): these rows are built from the type tables,
        // which had no sources, so an answer that cites an evidence item showed none. The answer's own `<field>_source`, wherever
        // the answer lives (a product question is asked under Impact but listed under every score).
        ...(chosen && !NOT_ASKED.has(v) ? typeTableSources(tableRows[0].field, given, config, evidence) : {}),
      }
    })
    if (unanswered) options.push({ value, name: notCovered, detail: '', points: stepPoints.get(key) ?? 0, score: explanation.final, chosen: true })
    rows.push({ key, label: wording.label, ask: wording.ask, kind: 'choice', options, points: stepPoints.get(key) ?? 0, ...(tableRows[0].part ? { part: tableRows[0].part } : {}) })
  }
  // (Not a care or education provider: the owners' question is not asked of its type, so not listed; 9.101.0.)
  if (carried && layer.overall.careTypes.includes(typeOf(gatedAnswers))) {
    const cellLow = Math.min(0, ...Object.values(layer.overall.cellPoints))
    const now = careCell(layer, gatedAnswers)
    const wording = layerWording(config, CARE_KEY)
    const cells = Object.keys(layer.overall.cellPoints).filter((c) => c !== 'other').sort((a, b) => layer.overall.cellPoints[b] - layer.overall.cellPoints[a])
    const top = Math.max(0, ...cells.map((c) => factor * (layer.overall.cellPoints[c] - cellLow)))
    rows.push({ key: CARE_KEY, label: wording.label, ask: wording.ask, kind: 'choice', points: stepPoints.get(CARE_KEY) ?? 0,
      options: cells.map((c) => {
        const earned = factor * (layer.overall.cellPoints[c] - cellLow)
        const medal = shareMedal(earned, top)
        // The cell follows the type and the owners, so only this employer's own shows a score.
        return { value: c, name: MEDALS[medal], detail: medal > 0 ? wording.names[c] ?? c : BASELINE_WORDS, medal, points: c === now ? stepPoints.get(CARE_KEY) ?? earned : earned,
          ...(c === now ? { score: explanation.final } : {}), chosen: c === now }
      }) })
  }
  // 9.101.1: an employer's size is neither better nor worse (the order guard leaves it unordered, and no size is marked down):
  // its levels show what each earns, without medals (a "Bronze" small size scored below a "Baseline" large one).
  for (const [i, row] of rows.entries()) {
    if (!UNRANKED.has(row.key)) continue
    rows[i] = { ...row, options: row.options.map((option) => {
      const { medal, ...rest } = option
      return medal === undefined ? rest : { ...rest, name: option.detail && option.detail !== BASELINE_WORDS ? option.detail : levelName(option.value), detail: '' }
    }) }
  }
  const medals = { earned: 0, max: 0, uncovered: 0 }
  // (A question not asked of this kind of employer isn't counted.)
  for (const row of rows.filter((r) => r.kind !== 'list' && r.relevant !== false && !BADGE_QUESTIONS[r.key] && r.options.some((option) => option.medal !== undefined))) {
    const chosen = row.options.find((option) => option.chosen)
    if (chosen?.medal === undefined) { medals.uncovered += 1; continue }
    medals.earned += chosen.medal
    medals.max += Math.max(...row.options.map((option) => option.medal ?? 0))
  }
  return { ...matrix, ...explanation, rows, medals }
}

// ── The whole scorecard for the UI ───────────────────────────────────────────────────────────────
/** One possible answer: what it would earn (its share at this employer), and the score it would give this employer. */
export interface ScorecardMatrixOption {
  value: string
  /** The answer in a few words ("Verified", "4 / 5", "Not found in the evidence"). */
  name: string
  /** What it means, when the scorecard says more than the name. */
  detail: string
  /**
   * What it earns, 0 or more: the employer's own answer, its share of the score; another, its share of the score it
   * would give (its points above its question's lowest answer, shared out as the breakdown does). A list item: what it
   * earns when found, or when absent (earnsWhen).
   */
  points: number
  /** A list item: whether it earns its points when it's found (praise, recognitions) or when it's absent (complaints). */
  earnsWhen?: 'found' | 'absent'
  /** v11: the employer's own medal's counted fact, from its cited item ("CMS 5-star rating"). */
  fact?: string
  /** Its medal: 0 Baseline, 1 Bronze, 2 Silver, 3 Gold, 4 Platinum, 5 Titanium (MEDALS); none when not covered, or for a question that earns nothing. */
  medal?: number
  /** A badge question's good answer (BADGE_QUESTIONS: an Area of Impact): shown as a badge, not a medal. */
  badge?: boolean
  /**
   * What the level takes, as the model is asked it (scorecard.MEDAL_THRESHOLDS, else the rubric's definition: the export's
   * citationCues), when it says more than the name and detail: the owner's ask (2026-10-06) that every medal's explicit
   * threshold shows on the site.
   */
  threshold?: string
  /**
   * This employer's score with this answer instead, the rest as it is (for a list item: with it found or not, the other
   * way from now). Missing when the answer can't change alone (overall sentiment follows the review rating).
   */
  score?: number
  chosen: boolean
  /** The question's ordinary answer (what most employers answer). */
  reference?: boolean
  /** The employer's answer: the sources it cites. */
  sources?: CitedSource[]
  /** The employer's answer when it found nothing or didn't settle the question: what the research checked. */
  checked?: string
}

export interface ScorecardMatrixRow {
  key: string
  label: string
  ask: string
  /** choice: one answer of several; number: a rating or share (sample values); list: items that count one by one. */
  kind: 'choice' | 'number' | 'list'
  options: ScorecardMatrixOption[]
  /** This employer's share of the score from this question (as in the breakdown). */
  points: number
  note?: string
  /**
   * 9.18.0: false for a question not asked of this kind of employer (a staffing firm's placements for a hospital): its levels
   * show what each earns, and its one chosen option says it's not relevant (the owner's ask, 2026-10-10: "Show all medals").
   */
  relevant?: boolean
  /** 9.101.1: a layer question's part of the answers (where its other levels' scores set it: a QoL question reading Org Health's). */
  part?: ScoreName
}

/** A rule of the score (weighing for size, lift, soft ceiling, limited information, findings, floors). */
export interface ScorecardMatrixRule {
  /** cap, harmful: v11's medal rules (Reach and Impact Measurement capped by their categories; a harmful business). */
  kind: 'size' | 'lift' | 'ceiling' | 'limited' | 'flag' | 'flagLimit' | 'floor' | 'cap' | 'harmful'
  label: string
  detail: string
  applied: boolean
  /** An applied finding or floor: the sources of the answers behind it. */
  sources?: CitedSource[]
}

/** A score's whole scorecard: the breakdown, every question with every answer it could have had, and the rules. */
export interface ScorecardMatrix extends ScoreExplanation {
  rows: ScorecardMatrixRow[]
  rules: ScorecardMatrixRule[]
  /** Medals earned across the questions and ratings, of the most they could earn; questions not covered earn none. */
  medals: { earned: number; max: number; uncovered: number }
}

const RATING_SAMPLES = [1, 2, 3, 3.5, 4, 4.5, 5]
// A share's lowest is just above 0% (0% counts as not found).
const SHARE_SAMPLES = [1, 20, 40, 60, 80, 100]
const percent = (share: number) => `${Math.round(share * 1000) / 10}%`

/** A level's name in words: "Large 1000 plus" reads "Large 1,000+", "Medium 100 to 999" "Medium 100–999". */
function levelName(value: string): string {
  // An absent answer shows as "Not recorded", never "Missing" (the owner, 2026-10-25: medal wording stays neutral).
  if (value === 'missing') return 'Not recorded'
  return humanize(value)
    .replace(/\b(\d{4,})\b/g, (digits) => Number(digits).toLocaleString('en-US'))
    .replace(/(\d[\d,]*) plus\b/g, '$1+')
    .replace(/(\d[\d,]*) to (\d[\d,]*)/g, '$1–$2')
}

/**
 * The answers a record weighting or floor applies to, as the tray names them: "Regulatory & Legal Compliance: Major
 * matter in sources; Matter Timing: 2 to 5 years ago / Within 2 years, or still open". A complaint theme: "Workplace
 * Basics in Reviews: Safe to speak up raised".
 */
function conditionWords(config: ScorecardConfig, condition: Condition): string {
  const labels = config.labels
  return Object.entries(condition).map(([key, wanted]) => {
    const list = labels?.lists[key]
    const sign = Object.values(config.lists).flat().find((entry) => entry?.key === key)?.sign ?? 1
    const values = wanted.map((value) => (list ? `${list.items[value] ?? humanize(value)}${sign < 0 ? ' raised' : ''}` : questionMedalName(config, key, value)))
    return `${answerLabel(config, key)}: ${values.join(' / ')}`
  }).join('; ')
}

/**
 * v11: a medal question with every level it could have had, best first (a level that hides the employer only when it's this
 * employer's): its medal and descriptor, what it takes, what it earns (this employer's: its share as counted; another: its
 * points over the question's lowest), and the score this employer would get with it.
 */
function medalRow(config: ScorecardConfig, score: ScoreName, owner: ScoreName, question: Question, answers: ScorecardAnswers, gatedAnswers: ScorecardAnswers,
  pointsNow: number, evidence?: EvidenceSource[], checked?: Record<string, number>): ScorecardMatrixRow {
  const medals = config.medals!
  const medalled = medalQuestion(medals, question.key)!
  const wording = config.labels?.questions[question.key]
  const hidden = medals.hiddenLevels?.[question.key] ?? []
  const lowest = owner === 'impact' ? Math.min(...medalled.levels.map((level) => level.points)) : 0
  const counted = countedLevels(medals, answers).get(question.key)!
  const now = answers[owner]?.[question.key]
  const options: ScorecardMatrixOption[] = [...medalled.levels]
    .filter((level) => !hidden.includes(level.name) || level.name === now)
    .sort((a, b) => b.medal - a.medal || b.points - a.points)
    .map((level) => {
      const chosen = level.name === counted.name
      const descriptor = wording?.names?.[level.name] || levelName(level.name)
      // What a level takes shows for achievements only: a level below nothing found (Safety's and the environment's
      // findings) is named for what the research didn't find, never by its finding (the tray's no-accusations rule).
      const takes = level.points >= 0 ? config.citationCues?.[question.key]?.levels[level.name]?.trim() ?? '' : ''
      const threshold = level.medal > 0 && takes && !sameWords(takes, descriptor) ? sentenceCase(takes) : ''
      const fact = chosen && typeof answers[owner]?.[`${question.key}_fact`] === 'string' ? String(answers[owner][`${question.key}_fact`]).trim() : ''
      return {
        value: level.name, name: levelMedalName(level),
        detail: level.medal > 0 ? descriptor : level.points >= 0 ? wording?.levels[level.name] ?? '' : BASELINE_WORDS, medal: level.medal,
        ...(threshold ? { threshold } : {}),
        // Another Impact answer: its share as it would count with it (a harmful business's take scales every share down, so
        // unscaled it had shown more than this employer's own better answer: Actalent's, 2026-10-08, ScoringLock.test.ts).
        points: chosen ? pointsNow : owner === 'impact' ? impactShareWith(config, withAnswer(answers, owner, question.key, level.name), question.key) : level.points - lowest,
        score: chosen ? scoreScorecard(config, gatedAnswers)[score] : scoreScorecard(config, withAnswer(gatedAnswers, owner, question.key, level.name))[score],
        chosen,
        ...(chosen && level.name !== medals.noneFound && now === level.name ? { sources: answerSources(config, owner, answers, question.key, evidence) } : {}),
        ...(chosen && level.name === medals.noneFound ? (() => { const note = checkedNote(config, owner, answers, question.key, true, checked); return note ? { checked: note } : {} })() : {}),
        ...(fact && now === level.name ? { fact } : {}),
      }
    })
  const under = medals.capped[question.key]
  // A category added after this employer's answer was written (9.10.0's Investment in Future Impact) has no answer at all,
  // where an answer that found nothing says so (none_found): it shows the Baseline, and says it wasn't asked yet.
  const notAsked = now === undefined && Object.keys(answers[owner] ?? {}).length > 0
  const note = notAsked ? 'Not asked yet: this category came after this employer\'s latest answer, and counts from its next one.'
    : under ? `Counts no higher than the best medal among ${listWords(under.map((key) => answerLabel(config, key)))}.` : undefined
  return { key: question.key, label: wording?.label ?? humanize(question.key), ask: wording?.ask ?? '', kind: 'choice', options, points: pointsNow, ...(note ? { note } : {}) }
}

const BASELINE_WORDS = 'The starting level: each level above it adds points.'

/**
 * Medals the tray does not list (2026-10-25, the owner: "Remove it from the tray"). accessibility is merged into inclusive_workforce
 * (python/scorecard_v11.py MERGED_INTO): no agent is asked it, so the tray shows no row for it. Display only: scores are unchanged.
 */
export const REMOVED_FROM_TRAY: readonly string[] = ['accessibility']

/** v11's Impact as a matrix: its medal questions' rows and its medal rules (the caps, a harmful business). */
function medalMatrix(config: ScorecardConfig, answers: ScorecardAnswers, gatedAnswers: ScorecardAnswers, evidence?: EvidenceSource[], checked?: Record<string, number>): ScorecardMatrix {
  const medals = config.medals!
  const explanation = medalExplanation(config, answers, evidence, checked)
  const pointsNow = new Map(explanation.answers.map((step) => [step.key, step.points]))
  // 2026-10-25 (the owner: "Remove it from the tray"): REMOVED_FROM_TRAY's medals are not listed. Display only: the score still
  // counts them (explanation and the layer are unchanged), and no row is listed for them.
  const rows = config.questions.impact.filter((question) => question.kind === 'medal' && !REMOVED_FROM_TRAY.includes(question.key))
    .map((question) => medalRow(config, 'impact', 'impact', question, answers, gatedAnswers, pointsNow.get(question.key) ?? 0, evidence, checked))
  const counted = countedLevels(medals, answers)
  const rules: ScorecardMatrixRule[] = Object.entries(medals.capped).map(([key, under]) => {
    const answered = medalQuestion(medals, key)?.levels.find((level) => level.name === answers.impact?.[key])
    return { kind: 'cap' as const, label: `${answerLabel(config, key)}: capped by its categories`, applied: Boolean(answered && answered.medal > counted.get(key)!.medal),
      detail: `${answerLabel(config, key)} counts no higher than the best medal among ${listWords(under.map((other) => answerLabel(config, other)))}.` }
  })
  const harmful = harmfulLevel(medals, answers)
  // 9.15.0: only the levels in `voids` (a core harmful business) void the medals; `ties` takes its points and keeps them.
  const shownLevel = (level: string) => HARMFUL_SHOWN[level] ?? levelName(level).toLowerCase()
  const takes = Object.entries(medals.harmful.points).filter(([, points]) => points < 0)
  const voiding = takes.filter(([level]) => medals.harmful.voids.includes(level))
  const keeping = takes.filter(([level]) => !medals.harmful.voids.includes(level))
  const capital = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}`
  rules.push({ kind: 'harmful', label: 'Line of business', applied: Boolean(harmful) || keeping.some(([level]) => answers.impact?.harmful_business === level),
    detail: [...voiding.map(([level, points]) => `${capital(shownLevel(level))}: its Impact medals don't count, its Impact score starts ${Math.abs(points)} points lower, and the live site doesn't show it.`),
      ...keeping.map(([level, points]) => `${capital(shownLevel(level))}: its Impact score starts ${Math.abs(points)} points lower and its medals still count; the live site doesn't show it if it has fewer than 100 staff.`)].join(' ') })
  const earned = rows.reduce((sum, row) => sum + (row.options.find((option) => option.chosen)?.medal ?? 0), 0)
  const max = rows.reduce((sum, row) => sum + Math.max(...row.options.map((option) => option.medal ?? 0)), 0)
  return { ...explanation, rows, rules, medals: { earned, max, uncovered: 0 } }
}

/**
 * Every question behind each score with every answer it could have had: what each answer would earn (its share of the
 * score it would give, as explainScorecard shares a score out) and the score this employer would get with it, the rest
 * of its answers as they are; then every rule, marked when it applies. For the scorecard tray in the UI.
 */
/**
 * 9.101.0 (the owner, 2026-10-22: "that categorization gets explicitly stated at the top of the medal window"): the category an
 * employer is evaluated as (its organisation type, the type's name and plural, its broad group: type_questions.json) and how
 * many questions its medals tray lists (each score's own and every question once): the same for every employer of the type.
 */
export interface ScorecardCategory { type: string; name: string; plural: string; group: string; questions: number; byScore: Record<ScoreName, number> }

export function scorecardCategory(gatedAnswers: ScorecardAnswers, matrix: Record<ScoreName, ScorecardMatrix>): ScorecardCategory {
  const type = typeOf(gatedAnswers)
  const info = getTypeQuestions()?.types[type]
  const keys = new Set<string>()
  const byScore = {} as Record<ScoreName, number>
  for (const score of SCORE_NAMES) {
    const rows = matrix[score]?.rows ?? []
    byScore[score] = rows.length
    for (const row of rows) keys.add(row.key)
  }
  const name = info?.name ?? humanize(type)
  return { type, name, plural: info?.plural ?? `${name.toLowerCase()} employers`, group: info?.group ?? 'Business', questions: keys.size, byScore }
}

/**
 * 9.101.0: the questions every employer of a type is scored on, per score: the tray of an answer that gives the type and
 * nothing else. Every employer of the type has these questions (ConsistentScoring.test.ts), whatever it answered; the tray
 * orders them by what each employer's answers earn.
 */
export function typeQuestionList(given: ScorecardConfig, type: string): Record<ScoreName, string[]> {
  const matrix = scorecardMatrix(given, { audit: {}, qualityOfLife: {}, impact: { organisation_type: type } }, [])
  return Object.fromEntries(SCORE_NAMES.map((score) => [score, matrix[score].rows.map((row) => row.key)])) as Record<ScoreName, string[]>
}

export function scorecardMatrix(given: ScorecardConfig, gatedAnswers: ScorecardAnswers, evidence?: EvidenceSource[], checked?: Record<string, number>): Record<ScoreName, ScorecardMatrix> {
  const config = configFor(given, gatedAnswers)
  const answers = normalizeAnswers(config, gatedAnswers)
  const withSources = (sources: CitedSource[]) => (sources.length > 0 ? { sources } : {})
  const checkedField = (note: string | undefined) => (note ? { checked: note } : {})
  const factField = (fact: string | undefined) => (fact ? { fact } : {})
  const temper = sizeTempered(config, answers)
  const labels = config.labels
  const unknownText = labels?.unknown ?? 'Not covered in the research'
  const employerWord = 'this employer'
  const out = {} as Record<ScoreName, ScorecardMatrix>
  for (const score of SCORE_NAMES) {
    if (config.medals && score === 'impact') {
      out.impact = medalMatrix(config, answers, gatedAnswers, evidence, checked)
      if (config.layer) out.impact = layeredMatrix(config, gatedAnswers, 'impact', out.impact, evidence, given)
      continue
    }
    const { explanation, shares } = explainScore(config, answers, score, temper, evidence, checked, gatedAnswers)
    const { weights, features: names } = config.points[score]
    const { factor } = config.stretch[score]
    // Another answer is scored as that employer would be (another size its own size's parts: configFor).
    const scoreWith = (someAnswers: ScorecardAnswers) => scoreScorecard(given, someAnswers)[score]
    // What an answer would earn: its points above its question's lowest answer, as its share of the score it would give
    // before any floor (with it instead, the rules are those answers'; the employer's own answer earns its share).
    // `above`: those points (a list item's own). An answer that can't change alone (overall sentiment, which follows the
    // review rating): at this employer's rate.
    const earnsWith = (above: number, aboveNow: number, someAnswers: ScorecardAnswers, alone: boolean) => {
      if (!alone) return shares.rate * above
      const total = shares.total - aboveNow + above
      if (total <= 0) return 0
      const normalized = normalizeAnswers(config, someAnswers)
      const after = afterAnswers(config, normalized, score, sizeTempered(config, normalized))
      return Math.max(0, after.apply(shares.lowPoints + total).unfloored - after.apply(shares.lowPoints).unfloored) * above / total * shares.displayScale
    }
    const aboveLowest = (group: string, points: number | undefined) => Math.max(0, (points ?? 0) - (shares.lowest.get(group) ?? points ?? 0))
    const earns = (group: string, someAnswers: ScorecardAnswers, alone = true) =>
      earnsWith(aboveLowest(group, groupPoints(config, someAnswers, score).get(group)), aboveLowest(group, shares.now.get(group)), someAnswers, alone)
    const pointsNow = new Map(explanation.answers.map((step) => [step.key, step.points]))
    const rows: ScorecardMatrixRow[] = []
    const row = (key: string, label: string, ask: string, kind: ScorecardMatrixRow['kind'], options: ScorecardMatrixOption[], note?: string) => {
      rows.push({ key, label, ask, kind, options, points: pointsNow.get(key) ?? 0, ...(note ? { note } : {}) })
    }

    for (const { owner, question } of questionsFor(config, score)) {
      if (question.kind === 'context') continue
      if (question.kind === 'medal') {
        rows.push(medalRow(config, score, owner, question, answers, gatedAnswers, pointsNow.get(question.key) ?? 0, evidence, checked))
        continue
      }
      const now = answers[owner]?.[question.key]
      // Not found is offered where the question allows it, and shown where an answer is missing (asked before the
      // question existed): either way it counts as the ordinary answer.
      const { followsRating, setBy, variants } = questionVariants(config, answers, owner, question, gatedAnswers)
      const rating = answers.qualityOfLife?.[config.reviewRating]
      const wording = labels?.questions[question.key]
      const ordinary = config.reference?.questions[question.key]
      // A question scaled by another (a mission's reach by mission centrality), or the one scaling others.
      const scaler = config.scaledBy?.[question.key]
      const scales = Object.entries(config.scaledBy ?? {}).filter(([, by]) => by === question.key).map(([key]) => labels?.questions[key]?.label ?? humanize(key))
      // A question with a full-credit bonus: the level that unlocks it (its lowest levels' scores sit far below).
      const held = config.penalties.filter((penalty) => penalty.score === score && Object.keys(penalty.when).length === 1 && penalty.when[question.key])
        .flatMap((penalty) => penalty.when[question.key])
      const above = question.levels.filter((level) => !held.includes(level.name) && isNumber(level.goodness)
        && held.every((name) => (levelOf(question, name)?.goodness ?? 0) < level.goodness!))
        .sort((a, b) => a.goodness! - b.goodness!)[0]
      const unlockMedal = held.length > 0 && above ? medalOf(config, owner, question, above.name) : undefined
      const unlock = unlockMedal === undefined ? '' : ` ${MEDALS[unlockMedal]} and above unlock this question's full-credit bonus (see Rules).`
      const baseNote = setBy === 'rating' ? `Set by the review rating (${rating} / 5) when there is one.`
        : setBy === 'subRatings' ? 'Set by the review page\'s sub-ratings when there are any.'
        : scaler ? `Counts in proportion to ${(labels?.questions[scaler]?.label ?? humanize(scaler)).toLowerCase()}: ${Math.round(scalerGoodness(config, answers, scaler) * 100)}% for ${employerWord}.`
        : scales.length > 0 ? `Also sets how much these count: ${scales.join(', ').toLowerCase()}.` : ''
      const note = (baseNote + unlock).trim() || undefined
      // Highest level first, not covered last.
      const rank = (value: string) => {
        if (value === config.unknown) return -Infinity
        if (question.kind === 'category') {
          const { features: names, weights } = config.points[owner]
          return weights[names.indexOf(`${question.key}=${value}`)] ?? 0
        }
        return levelOf(question, value)?.goodness ?? 0
      }
      const badges = BADGE_QUESTIONS[question.key]
      // A level a rating sets: the row's points hold the rating's own share too (credited to this row), and each other
      // level is varied without the rating, so it's shown with that share added, as if the rating had set it (2026-10-06:
      // Alpaca Health's very positive showed fewer points than its positive; ScoringLock.test.ts).
      const nowVariant = followsRating ? variants.find(({ value }) => value === (now === undefined || now === null ? config.unknown : String(now))) : undefined
      const ratingShare = nowVariant ? Math.max(0, (pointsNow.get(question.key) ?? 0) - earns(question.key, nowVariant.answers, false)) : 0
      const ordered = [...variants].sort((a, b) => rank(b.value) - rank(a.value))
        .filter(({ value }) => !badges?.hides.includes(value) || value === now)
      row(question.key, wording?.label ?? humanize(question.key), wording?.ask ?? '', 'choice', ordered.map(({ value, answers: someAnswers }) => {
        const unknown = value === config.unknown
        // The medal, with its descriptor (what the level guarantees) beneath; Baseline with what it is.
        const medal = unknown ? undefined : medalOf(config, owner, question, value)
        const descriptor = wording?.names?.[value] ?? levelName(value)
        const badge = Boolean(badges && !unknown && medal === undefined && !badges.hides.includes(value))
        const name = unknown ? unknownText : badge ? badgeName(descriptor) : medal === undefined ? descriptor : MEDALS[medal]
        // A badge question's Baseline (an ordinary business) says only "Baseline" (the owner, 2026-10-06).
        const plainBaseline = Boolean(badges) && medal === 0
        const detail = unknown || plainBaseline ? '' : medal === undefined ? '' : medal === 0 ? wording?.levels[value] ?? '' : descriptor
        const chosen = unknown ? now === undefined || now === null || now === config.unknown : now === value
        const scoreThen = followsRating ? undefined : chosen ? explanation.final : scoreWith(someAnswers)
        // Shown for achievements only: at or above the ordinary answer (below it, the descriptor names no finding).
        const achieved = ordinary === undefined ? (medal ?? 0) > 0 : rank(value) >= rank(ordinary)
        const definition = unknown || !achieved || plainBaseline ? '' : config.citationCues?.[question.key]?.levels[value]?.trim() ?? ''
        const threshold = definition && !sameWords(definition, detail) && !sameWords(definition, name) ? sentenceCase(definition) : ''
        return {
          value, name, detail: detail.toLowerCase() === name.toLowerCase() ? '' : detail, ...(medal === undefined ? {} : { medal }),
          ...(badge ? { badge } : {}),
          ...(threshold ? { threshold } : {}),
          points: chosen ? pointsNow.get(question.key) ?? 0 : earns(question.key, someAnswers, !followsRating) + ratingShare,
          ...(scoreThen === undefined ? {} : { score: scoreThen }),
          chosen,
          ...(ordinary !== undefined ? { reference: value === ordinary } : {}),
          ...(chosen && !unknown ? withSources(answerSources(config, score, answers, question.key, evidence)) : {}),
          ...(chosen ? checkedField(checkedNote(config, score, answers, question.key, !unknown, checked)) : {}),
          // 9.92.0 (numbers first): the number the level rests on, with its band ("3.6 out of 5 ... (positive: 3.6 to 4.1)").
          ...(chosen && !unknown ? factField(levelFact(config, answers, question.key, evidence)) : {}),
        }
      }), note)
    }

    // The seriousness of the most serious legal matter (config.gravity), after its timing: not a scored question, it sets how
    // much that matter's answers weigh; each option shows this employer's score with it. Only with a legal matter.
    const gravity = config.gravity
    const matter = answers.audit?.legal_severity
    if (score === 'audit' && gravity && matter !== undefined && matter !== null && matter !== 'none_found' && matter !== config.unknown) {
      const wording = labels?.questions[gravity.question]
      const now = answers.audit?.[gravity.question]
      const known = typeof now === 'string' && gravity.levels.includes(now)
      const options: ScorecardMatrixOption[] = [...gravity.levels, config.unknown].map((value) => {
        const unknown = value === config.unknown
        const chosen = unknown ? !known : now === value
        const name = unknown ? unknownText : wording?.names?.[value] ?? levelName(value)
        const detail = unknown ? '' : wording?.levels[value] ?? ''
        return {
          value, name, detail: detail.toLowerCase() === name.toLowerCase() ? '' : detail, points: 0,
          // From the answers as given: a grave matter's lift to serious (impliedLevels) goes with it (8.32.0). Its own: the
          // score with v11's Executive Pay points (explanation.final; Abbott's had shown 1 point short, 2026-10-08).
          score: chosen ? explanation.final : scoreWith(withAnswer(gatedAnswers, 'audit', gravity.question, unknown ? null : value)), chosen,
        }
      })
      const at = rows.findIndex((r) => r.key === 'issue_recency')
      rows.splice(at >= 0 ? at + 1 : rows.length, 0, {
        key: gravity.question, label: wording?.label ?? 'Seriousness', ask: wording?.ask ?? '', kind: 'choice', options, points: 0,
        note: 'Sets how much the answers on its most serious legal matter weigh: a paperwork or procedural matter a quarter, a dispute with another company half, the rest in full.',
      })
    }

    for (const { key, scale } of config.numbers[score] ?? []) {
      const now = answers[score]?.[key]
      const known = isNumber(now) && now > 0 && now <= scale
      // The levels, highest first, each shown once: the employer's own value stands in for the sample on its level.
      // One sample per medal tier (its threshold; Baseline at the bottom of the scale).
      const tiers = (labels?.numbers[key]?.levels ?? []).map(([atLeast]) => Math.max(atLeast, scale === 5 ? 1 : SHARE_SAMPLES[0]))
      let samples = tiers.length > 0 ? tiers : [...(scale === 5 ? RATING_SAMPLES : SHARE_SAMPLES)]
      if (known && !samples.includes(now)) samples = [...samples.filter((value) => numberLevel(config, key, value) !== numberLevel(config, key, now)), now]
      samples.sort((a, b) => b - a)
      const wording = labels?.numbers[key]
      row(key, wording?.label ?? humanize(key), wording?.ask ?? '', 'number', [...samples, null].map((value) => {
        // "Not found" keeps an answer that counts as not found (a 0% share, say): it still counts as answered.
        // From the answers as given: a level a rating sets (v7 reviewBands) follows the rating the option sets.
        const someAnswers = withAnswer(gatedAnswers, score, key, value === null && !known ? now ?? null : value)
        const chosen = value === null ? !known : known && now === value
        const scoreThen = chosen ? explanation.final : scoreWith(someAnswers)
        return {
          value: value === null ? config.unknown : String(value),
          name: value === null ? unknownText : MEDALS[numberMedal(config, key, value)],
          detail: value === null || numberMedal(config, key, value) === 0 ? '' : numberLevel(config, key, value),
          ...(value === null ? {} : { medal: numberMedal(config, key, value) }),
          points: chosen ? pointsNow.get(key) ?? 0 : earns(key, someAnswers),
          score: scoreThen,
          chosen,
          ...(value !== null && known && now === value ? withSources(answerSources(config, score, answers, key, evidence)) : {}),
          ...(value !== null && known && now === value ? factField(numberFact(config, score, answers, key, evidence)) : {}),
          ...(value === null && !known ? checkedField(checkedNote(config, score, answers, key, false, checked)) : {}),
          ...(config.reference ? { reference: value === config.reference.numbers[key] } : {}),
        }
      }))
    }

    // Items counted one by one (themes, recognitions): only those that count, and any found. An item that adds points
    // earns them when found; one that takes points (a repeated complaint) earns them when it's absent.
    const listRow = (key: string, label: string, ask: string, items: string[], found: Set<string>, itemName: (item: string) => string,
      toggled: (item: string, on: boolean) => ScorecardAnswers, featureName: (item: string) => string) => {
      const listed = (every: boolean) => items.flatMap((item) => {
        const i = names.indexOf(featureName(item))
        const weight = i === -1 ? 0 : weights[i]
        const chosen = found.has(item)
        if (!every && !chosen && Math.abs(factor * weight) < 0.05) return []
        // Earning now (praise found, a complaint absent): its share. Otherwise: what it would earn the other way.
        const earning = chosen === weight > 0
        const scoreThen = scoreWith(toggled(item, !chosen))
        return [{ value: item, name: itemName(item), detail: '',
          points: earning ? shares.rate * Math.abs(weight) : earnsWith(Math.abs(weight), 0, toggled(item, !chosen), true),
          earnsWhen: weight < 0 ? 'absent' as const : 'found' as const,
          score: scoreThen, chosen, ...(chosen ? withSources(answerSources(config, score, answers, key, evidence, [item])) : {}) }]
      })
      // 9.101.0: the list is the score's, whatever was found: when none of its items moves the score by 0.05 or more and none
      // was found, every item is listed (with what little each earns), so the row is never there for some employers only.
      const some = listed(false)
      const options = some.length > 0 ? some : listed(true)
      if (options.length > 0) row(key, label, ask, 'list', options, found.size === 0 ? checkedNote(config, score, answers, key, false, checked) : undefined)
    }
    for (const { key, items, sign } of config.lists[score] ?? []) {
      const chosen = (Array.isArray(answers[score]?.[key]) ? answers[score][key] : []) as Array<{ item?: string }>
      // Another set of items is scored from the answers as given (9.18.0's layer reads them before the scorer's own rules).
      const given = (Array.isArray(gatedAnswers[score]?.[key]) ? gatedAnswers[score][key] : []) as Array<{ item?: string }>
      const wording = labels?.lists[key]
      listRow(key, wording?.label ?? humanize(key), wording?.ask ?? '', items, new Set(chosen.map((entry) => String(entry?.item ?? ''))),
        (item) => wording?.items[item] ?? humanize(item),
        (item, on) => withAnswer(gatedAnswers, score, key, on ? [...given, { item }] : given.filter((entry) => entry?.item !== item)),
        (item) => `${key}:${item}${sign > 0 ? '+' : '-'}`)
    }
    const tags = (Array.isArray(answers.tags) ? answers.tags : []) as Array<{ tag?: string }>
    const givenTags = (Array.isArray(gatedAnswers.tags) ? gatedAnswers.tags : []) as Array<{ tag?: string }>
    listRow('tags', 'Recognitions', 'Certifications and ownership that count in its favour.', config.tags,
      new Set(tags.map((entry) => String(entry?.tag ?? ''))), (tag) => labels?.tags[tag] ?? humanize(tag),
      (tag, on) => ({ ...gatedAnswers, tags: on ? [...givenTags, { tag }] : givenTags.filter((entry) => entry?.tag !== tag) }), (tag) => `tag:${tag}`)

    const rules: ScorecardMatrixRule[] = []
    // An applied finding or floor: the sources of the answers its conditions matched.
    const ruleSources = (applied: boolean, when: Condition) => {
      if (!applied) return {}
      const found = Object.entries(when).flatMap(([key, wanted]) => {
        const owner = ownerOf(config, key)
        if (!owner) return []
        const list = (config.lists[owner] ?? []).some((l) => l.key === key)
        return answerSources(config, owner, answers, key, evidence, list ? wanted : undefined)
      })
      return withSources(found.filter((source, i) => found.findIndex((other) => other.n === source.n) === i))
    }
    const temperConfig = config.sizeTemper
    if (score === 'audit' && temperConfig) {
      const sizes = Object.entries(temperConfig.t)
        .map(([size, t]) => `${SIZE_WORDS[size] ?? levelName(size)} staff ${percent(t)}`).join('; ')
      rules.push({ kind: 'size', label: 'Weighed for size', applied: temper.t < 1 && temper.questions.size > 0,
        detail: `Larger employers draw more legal, regulatory and press attention whatever their conduct, so their answers on their record earn more: their distance from the best answer counts ${sizes}.` })
    }
    const lift = config.lift[score] ?? 0
    if (lift) rules.push({ kind: 'lift', label: 'Lift', applied: true, detail: `Every employer's score starts ${lift} points up.` })
    const knee = config.ceilingKnee ?? 100
    if (knee < 100) {
      rules.push({ kind: 'ceiling', label: 'Soft ceiling', applied: shares.bent,
        detail: config.ceilingTop?.[score] !== undefined
          ? `Above ${knee}, a score grows more slowly, reaching 100 with the best answers the scorecard allows, so strong employers keep their order.`
          : `Above ${knee}, a score grows more slowly toward 100 without reaching it, so strong employers keep their order.` })
    }
    const trust = config.trustAt[score]
    if (trust !== undefined) {
      const neutral = config.neutral[score] ?? 50
      rules.push({ kind: 'limited', label: 'Limited information', applied: knownShare(config, answers, score) < trust,
        detail: `With fewer than ${percent(trust)} of its questions answered, a score is drawn toward ${neutral}, and below ${percent(config.limitedBelow)} it's labelled limited information.` })
    }
    // The record multipliers as full-credit bonuses, one per question: what each lower level unlocks, and that higher
    // levels unlock it all.
    const flags = config.penalties.filter((penalty) => penalty.score === score)
    const bonuses = new Map<string, { keys: string[]; steps: Array<{ words: string; share: number; tempered: string }>; applied: boolean; when: Condition }>()
    for (const penalty of flags) {
      const keys = Object.keys(penalty.when)
      const bonus = bonuses.get(keys.join('+')) ?? { keys, steps: [], applied: false, when: {} }
      const tempered = penalty.sizeTempered && temperConfig
        ? ` (for a big employer: ${Object.entries(temperConfig.t).map(([size, t]) => `${SIZE_WORDS[size] ?? levelName(size)} staff ${wholePercent(1 - config.maxTake * penalty.take * t)}`).join('; ')})`
        : ''
      bonus.steps.push({ words: levelWords(config, penalty.when), share: 1 - config.maxTake * penalty.take, tempered })
      if (matches(config, answers, penalty.when)) {
        bonus.applied = true
        for (const [key, wanted] of Object.entries(penalty.when)) bonus.when[key] = [...new Set([...(bonus.when[key] ?? []), ...wanted])]
      }
      bonuses.set(keys.join('+'), bonus)
    }
    for (const bonus of bonuses.values()) {
      const list = bonus.keys.some((key) => Object.values(config.lists).flat().some((entry) => entry?.key === key))
      const steps = [...bonus.steps].sort((a, b) => a.share - b.share).map((step) => `${step.words}: ${wholePercent(step.share)}${step.tempered}`)
      const legal = bonus.keys.every((key) => config.legalCluster?.questions.includes(key))
      rules.push({ kind: 'flag', label: `Full-credit bonus: ${bonus.keys.map((key) => answerLabel(config, key)).join(' & ')}`, applied: bonus.applied,
        ...ruleSources(bonus.applied, bonus.when),
        detail: `${steps.join(' · ')} of everything above ${config.scoreFloor}. ${list ? 'Earning them unlocks' : 'Higher levels unlock'} the full 100%.`
          + (legal ? ' Legal record: answers about the same matter count it once; separate matters each count.' : '') })
    }
    if (flags.length > 0) {
      rules.push({ kind: 'flagLimit', label: 'Full-credit bonuses together', applied: rules.some((rule) => rule.kind === 'flag' && rule.applied),
        detail: `They combine, and at least ${wholePercent(1 - config.maxTake)} of everything above ${config.scoreFloor} always counts.` })
    }
    for (const rule of config.floors.filter((floor) => floor.score === score)) {
      const applied = matches(config, answers, rule.when)
      rules.push({ kind: 'floor', label: `Floor at ${rule.floor}`, applied, ...ruleSources(applied, rule.when),
        detail: `With ${conditionWords(config, rule.when)}, the score is at least ${rule.floor}: what it takes to get there is added.` })
    }
    const medals = { earned: 0, max: 0, uncovered: 0 }
    // Badge questions aren't medals: they stay out of the count.
    for (const row of rows.filter((r) => r.kind !== 'list' && !BADGE_QUESTIONS[r.key] && r.options.some((option) => option.medal !== undefined))) {
      const chosen = row.options.find((option) => option.chosen)
      if (chosen?.medal === undefined) { medals.uncovered += 1; continue }
      medals.earned += chosen.medal
      medals.max += Math.max(...row.options.map((option) => option.medal ?? 0))
    }
    out[score] = { ...explanation, rows, rules, medals }
    if (config.layer) out[score] = layeredMatrix(config, gatedAnswers, score, out[score], evidence, given)
  }
  // 2026-10-25 (the owner: the highest impact medals at the top of the medal view): every tab's rows in MedalOrder.ts's order.
  for (const score of SCORE_NAMES) out[score] = { ...out[score], rows: orderedRows(out[score].rows) }
  return out
}
