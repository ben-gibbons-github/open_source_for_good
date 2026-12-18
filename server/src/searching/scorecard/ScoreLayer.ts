/**
 * 9.18.0: the scores fitted to the readers' grades (the owner, 2026-10-10: "yes move this to the server"; the vibe goal's
 * pipeline, which agreed 0.853 with two blind readings on a hidden half and 0.876 on 180 employers no fit had seen:
 * python/experiments/2026-10-10_vibe_server_port.ipynb, 2026-10-10_vibe_fresh_score.ipynb).
 *
 * Each score is the scorecard's own (its medals, fitted points, flags and re-balance) times a scale, plus an intercept and
 * the points of a table of answers fitted to that score's reading: its own questions, the organisation's type and ownership,
 * the levels read for its kind of work (prompts/company_ai_v8/layer.json, written by python/experiments/tools/vibe_server.py).
 * The scores are on the readers' scale: 65 an ordinary employer, 75-90 clearly good, under 50 one the readers wouldn't list.
 * The overall is the scores' weighted mean (the readers weigh Quality of Life and Impact less than Org Health) plus the
 * points of the employer's type and of a care or education employer's owners, which Impact carries so the site's
 * weighted mean (scoreEmployer.ts, with `weights`) gives the same order. Python mirror: tools/vibe_server.apply_layer.
 */
import type { ScoreName } from './CompanyScorecard.js'

type Answers = Record<string, any> | null | undefined

/** A column of a score's table: the points an employer earns when its value is one of `levels`. */
export interface LayerRow {
  question: string
  levels: string[]
  points: number
  /** Read from an answer: the part and field, the value when it's absent, and a map from a rare level to the one it counts as. */
  part?: ScoreName
  field?: string
  missing?: string
  map?: Record<string, string>
  /** Or derived: a band of a number (`band`), a staffing firm's size (`staffingSize`), a hand answer's clean record (`handClean`),
   *  or an answer read like any other but counted only inside one organisation type (`typed`, with `onlyType`). */
  derived?: 'band' | 'staffingSize' | 'handClean' | 'typed' | 'routineRecord'
  /** 9.110.0: a `routineRecord` row's routine levels of the clean record's questions (CLEAN_LEVELS), e.g. legal_severity minor. */
  routine?: Record<string, string[]>
  /** 9.50.0 (the owner, 2026-10-14: "add scoring refits inside sub categories. As long as the refit applies equally to all
   *  jobs inside a sub category, it's totally fair"): the row counts only for employers of this organisation type; for every
   *  other employer its value is 'n/a' (not asked: no points, no row in the tray). */
  onlyType?: string
  /** 9.51.0: the row counts only when an earlier answer holds one of these levels (else 'n/a'): a follow-up question. */
  when?: { part: string; field: string; levels: string[]; missing?: string }
  edges?: number[]
  labels?: string[]
  /** A band includes its upper edge (pandas.cut's right=True) or its lower one. */
  right?: boolean
  /** A band only staffing firms have (everyone else 'n/a'). */
  staffingOnly?: boolean
}

/**
 * 9.91.0 (goal agent 10; the owner, 2026-10-14: refits are taken category by category): a type's own scale and intercept.
 * An employer of the type is scored with the score's intercept plus `intercept` and its scale times `scale` (1 keeps the
 * pooled scale), so a layer refit or a fit inside one type changes only that type. Fitted values are shrunk toward the
 * pooled ones by n / (n + k), k chosen on the judge split (python/experiments/goal10_2026_10_20/). A scale above 0 keeps
 * every question's order (the scorecard's base is ordered).
 */
export interface TypedAffine { intercept?: number; scale?: number }

export interface ScoreLayer {
  about?: string
  /** 9.101.1: the orders the order guard keeps (python/experiments/tools/order_guard.py), best level first, by question. */
  orders?: Record<string, string[]>
  /** The pipeline version the layer was fitted and exported under (python/pipeline_version.py), for the medals view's debug block. */
  pipelineVersion?: string
  /** 2026-10-24: the post-scoring weights version (python/pipeline_version.py WEIGHTS_VERSION), stamped on the scorecards it scores. */
  weightsVersion?: string
  /** The tray's words for the layer's own questions (the table's bands, the levels read by hand, the care cell). */
  labels?: LayerLabels
  scores: Record<ScoreName, { intercept: number; scale: number; rows: LayerRow[]; typed?: Record<string, TypedAffine> }>
  /** The overall's weight of each score (and the site's default weighting of its sliders at 1). */
  weights: Record<ScoreName, number>
  overall: {
    carriedBy: ScoreName
    /** The overall's points times this, in the carrying score, keep the weighted mean the overall. */
    factor: number
    typePoints: Record<string, number>
    careTypes: string[]
    investorOwners: string[]
    cellPoints: Record<string, number>
    harmfulTypes: string[]
    harmfulPoints: number
  }
}

/**
 * 9.38.0: a hand answer written by a small-model scoring worker (python/hand_score.py: `--who hk-N`, batch id
 * `hand-<date>-hk-N`). Such answers are marked answers.audit.scored_by 'worker' beside answered_by 'hand'. Since 9.101.0
 * (the owner, 2026-10-22: "all employers in the same category get the same set of medals applied to them") the mark is
 * provenance only: every answer is scored with the one layer, whoever wrote it (CompanyScorecard.configFor).
 */
export function isWorkerBatchId(localId: string | null | undefined): boolean {
  // 9.40.1: `sn-N` too (a stronger model's subagents on the same queue): the layer is about the queue's employers, the top
  // of the vibe ranks, and not about who wrote the answer. A trial of 41 employers answered again by sonnet agreed with
  // blind readers at 0.62 under the sessions' hand layer and 0.68 under this one (2026-10-12_worker_layer.ipynb).
  return /^hand-\d{4}-\d{2}-\d{2}-(?:hk|sn)-/.test(String(localId ?? ''))
}

const STAFFING = 'staffing_or_recruiting'

/**
 * 9.101.0, one scoring per category (the owner, 2026-10-22: "all employers in the same category get the same set of medals
 * applied to them ... Consistent & fair evaluations need to be one of the pillars of the system"): the questions asked of
 * each organisation type beside the ones asked of every employer (prompts/company_ai_v8/type_questions.json, exported from
 * python/hand_score.TYPE_QUESTIONS by python/experiments/consistency_2026_10_22/export_types.py). A question listed for
 * some types is asked of those types only: for every other employer a layer row that reads it counts nothing (as `n/a`)
 * and the tray does not list it, whatever its answer holds (a stored answer typed again keeps its old type's fields).
 * A question listed for no type is asked of every employer. Loaded by CompanyScorecard.loadScorecardConfig.
 */
export interface TypeInfo { name: string; plural: string; group: string; questions: string[] }
/** 2026-10-25: a listed question asked only when `part.field` holds one of `levels` (an absent answer reads as `missing`). */
export interface AskedWhen { part: string; field: string; levels: string[]; missing?: string }
export interface TypeQuestions { types: Record<string, TypeInfo>; groups?: Record<string, string>; askedWhen?: Record<string, AskedWhen> }

let typeQuestions: TypeQuestions | null = null
let askedOfTypes = new Map<string, Set<string>>()

export function setTypeQuestions(given: TypeQuestions | null): void {
  typeQuestions = given
  askedOfTypes = new Map()
  for (const [type, info] of Object.entries(given?.types ?? {})) {
    for (const field of info.questions) askedOfTypes.set(field, (askedOfTypes.get(field) ?? new Set()).add(type))
  }
}

export function getTypeQuestions(): TypeQuestions | null {
  return typeQuestions
}

/** Whether an employer of this type is asked the question (a field no type lists is asked of everyone). */
export function askedOfType(field: string | undefined, type: string): boolean {
  if (!field) return true
  const types = askedOfTypes.get(field)
  return !types || types.has(type)
}

/** The organisation type an answer is scored as ('other' when it gives none). */
export function typeOf(answers: Answers): string {
  return organisationType(answers)
}
const SIZE_MERGE: Record<string, string> = { small_10_to_99: 'small or micro', micro_under_10: 'small or micro' }

/** A stored answer as the fit read it (Python's str()): a boolean 'True' or 'False'. */
function asText(value: unknown): string {
  if (typeof value === 'boolean') return value ? 'True' : 'False'
  return String(value)
}

function organisationType(answers: Answers): string {
  const value = answers?.impact?.organisation_type
  return typeof value === 'string' && value ? value : 'other'
}

/** pandas.cut for one number: its band's label, 'nan' outside the edges. */
function band(value: number, edges: number[], labels: string[], right: boolean): string {
  for (let i = 0; i < edges.length - 1; i++) {
    const [low, high] = [edges[i], edges[i + 1]]
    if (right ? value > low && value <= high : value >= low && value < high) return labels[i]
  }
  return 'nan'
}

// 9.20.0: a clean record in a hand answer (9.101.0: in any answer, whoever wrote it; see handClean). Readers grade an employer whose hand answer finds nothing against it (no legal matter,
// no worker-protection finding, no harm to the people it serves) 5.5-6.4 points above the layer, but one whose Gemini answer finds
// the same only 1.3-1.7 above (1,152 hand-answered employers read from their hand summaries: python/experiments/
// 2026-10-11_hand_clean_lift.ipynb). A hand answer states a clean record outright ("Web search found no lawsuits, fines,
// regulatory actions..."), after a grader's own reading of the evidence (and, from 9.19.0, their own searches); readers, like
// visitors reading the same summaries, take it at its word. The lift held for 9.18 and 9.19 hand answers alike. Its points (Org
// Health and Impact rows in layer.json; the overall follows their weighted mean) go into each score's start, with a note in the
// tray, so a hand answer's "nothing found" earns no medal (Baseline stays what nothing found earns).
const CLEAN_LEVELS: Record<string, { part: 'audit' | 'impact'; levels: readonly string[] }> = {
  legal_severity: { part: 'audit', levels: ['none_found'] },
  worker_protection: { part: 'audit', levels: ['none_found', 'exemplary_practices'] },
  harm_to_people_served: { part: 'impact', levels: ['none_found', 'reduces_harm', 'leads_harm_reduction'] },
}

/**
 * An answer whose record is clean (CLEAN_LEVELS; not answered counts as nothing found). Until 9.101.0 only a hand answer's
 * (answers.audit.answered_by 'hand'); since then any answer's, so the same answers earn the same points whoever wrote them
 * (the owner's consistency pillar, 2026-10-22). The row's name (`derived: 'handClean'`) is kept for the layer files.
 */
export function handClean(answers: Answers): boolean {
  return Object.entries(CLEAN_LEVELS).every(([field, { part, levels }]) => {
    const value = answers?.[part]?.[field]
    return value === undefined || value === null || levels.includes(String(value))
  })
}

/**
 * 9.110.0 (the owner's ruling of 2026-10-22, "we can cap single lawsuit findings if that improves the score", with "findings
 * always cost"; the coordinator, 2026-10-24: a type's routine legal finding may cost less, its total kept at least the guard's
 * margin under nothing found): a record whose findings are all routine. Not clean (handClean), and every one of the clean
 * record's questions at nothing found or at a routine level the row names (`routine`; unanswered counts as nothing found).
 * Its typed rows earn a bonus under the clean record's own points less the margin, so the record's rungs stay in order:
 * clean > routine findings only > a finding beyond routine. Any one question's change keeps an employer on its rung or moves
 * it along them, so a finding never earns in the tray (where a legal_severity relief alone did, with the matter still cited by
 * the other legal questions: goal agent 29). Readers grade care employers with one routine matter well above what the matter
 * cost (python/experiments/2026-10-24_care_questions_routine_record.ipynb).
 */
export function routineRecord(answers: Answers, routine: Record<string, string[]> | undefined): boolean {
  if (handClean(answers)) return false
  return Object.entries(CLEAN_LEVELS).every(([field, { part, levels }]) => {
    const value = answers?.[part]?.[field]
    if (value === undefined || value === null || levels.includes(String(value))) return true
    return (routine?.[field] ?? []).includes(String(value))
  })
}

/** A column's value for these answers (the gated answers, before the scorer's own rules). */
export function layerValue(row: LayerRow, answers: Answers): string {
  if (row.onlyType && organisationType(answers) !== row.onlyType) return 'n/a'
  // 9.101.0: a question not asked of this type counts nothing, whatever the answer holds.
  if (!askedOfType(row.field, organisationType(answers))) return 'n/a'
  return readAnswer(row, answers)
}

/** layerValue past its type checks (the row counts for this employer's type and is asked of it). */
function readAnswer(row: LayerRow, answers: Answers): string {
  if (row.when) {
    const holder = answers?.[row.when.part]
    const given = holder && Object.prototype.hasOwnProperty.call(holder, row.when.field) ? holder[row.when.field] : undefined
    const text = given === undefined || given === null ? row.when.missing ?? 'missing' : asText(given)
    if (!row.when.levels.includes(text)) return 'n/a'
  }
  if (row.derived === 'handClean') return handClean(answers) ? 'yes' : 'n/a'
  if (row.derived === 'routineRecord') return routineRecord(answers, row.routine) ? 'yes' : 'n/a'
  if (row.derived === 'band') {
    if (row.staffingOnly && organisationType(answers) !== STAFFING) return 'n/a'
    const value = answers?.[row.part!]?.[row.field!]
    return typeof value === 'number' && Number.isFinite(value) ? band(value, row.edges!, row.labels!, Boolean(row.right)) : 'unknown'
  }
  if (row.derived === 'staffingSize') {
    if (organisationType(answers) !== STAFFING) return 'n/a'
    const size = answers?.audit?.organisation_size
    const text = size === undefined ? 'unknown' : asText(size)
    return SIZE_MERGE[text] ?? text
  }
  const part = answers?.[row.part!]
  const value = part && Object.prototype.hasOwnProperty.call(part, row.field!) ? part[row.field!] : undefined
  // No answer, or null (not answered either): the column's default.
  const text = value === undefined || value === null ? row.missing ?? 'missing' : asText(value)
  return row.map?.[text] ?? text
}

/** A care or education employer's cell by its owners (vibe_stack.care_cell), else 'other'. */
export function careCell(layer: ScoreLayer, answers: Answers): string {
  if (!layer.overall.careTypes.includes(organisationType(answers))) return 'other'
  const owner = String(answers?.audit?.ownership_structure ?? 'unknown')
  return layer.overall.investorOwners.includes(owner) ? 'care/education, investor or listed' : 'care/education, other owners'
}

/** The overall's own points: a harmful type's deduction, the type's points and the care cell's. */
export function overallPoints(layer: ScoreLayer, answers: Answers): { type: number; cell: number; harmful: number; total: number } {
  const type = organisationType(answers)
  const harmful = layer.overall.harmfulTypes.includes(type) ? layer.overall.harmfulPoints : 0
  const typePoints = layer.overall.typePoints[type] ?? 0
  const cell = layer.overall.cellPoints[careCell(layer, answers)] ?? 0
  return { type: typePoints, cell, harmful, total: harmful + typePoints + cell }
}

/** A score's intercept and scale for these answers: the pooled ones, with the employer type's own (`typed`) where it has them. */
export function layerAffine(layer: ScoreLayer, score: ScoreName, answers: Answers): { intercept: number; scale: number } {
  const part = layer.scores[score]
  const own = part.typed?.[organisationType(answers)]
  return { intercept: part.intercept + (own?.intercept ?? 0), scale: part.scale * (own?.scale ?? 1) }
}

/**
 * 9.101.1: a score's rows that can count for an employer of this type: every row but those typed for another type (which
 * read `n/a` for it and never name that level). Indexed once per layer part and type, so scoring an employer reads its
 * own type's rows only (a fifth of the one layer's), which the tray's what-if scores call hundreds of times.
 */
/** Rows that read the answer the same way (the same part, field, default, map, band...), with what each value earns in all of them. */
interface RowReader { row: LayerRow; points: Map<string, number> }
interface TypeEntry { rows: LayerRow[]; readers: RowReader[]; constant: number }
const TYPE_ROWS = new WeakMap<object, { length: number; byType: Map<string, TypeEntry> }>()

function typeEntry(part: { rows: LayerRow[] }, answers: Answers): TypeEntry {
  let cached = TYPE_ROWS.get(part)
  if (!cached || cached.length !== part.rows.length) {
    cached = { length: part.rows.length, byType: new Map() }
    TYPE_ROWS.set(part, cached)
  }
  const type = organisationType(answers)
  let entry = cached.byType.get(type)
  if (!entry) {
    const rows = part.rows.filter((row) => !row.onlyType || row.onlyType === type)
    const byReader = new Map<string, RowReader>()
    for (const row of rows) {
      const { question: _q, levels: _l, points: _p, fit: _f, source: _s, onlyType: _o, ...reads } = row as LayerRow & { fit?: unknown; source?: unknown }
      const key = JSON.stringify(reads)
      const reader = byReader.get(key) ?? { row, points: new Map<string, number>() }
      for (const level of row.levels) reader.points.set(level, (reader.points.get(level) ?? 0) + row.points)
      byReader.set(key, reader)
    }
    // A question not asked of the type, and a staffing firm's own rows for anyone else, read `n/a` whatever the answer: their
    // points are a constant of the type.
    let constant = 0
    const readers: RowReader[] = []
    for (const reader of byReader.values()) {
      const fixed = !askedOfType(reader.row.field, type) || ((reader.row.staffingOnly || reader.row.derived === 'staffingSize') && type !== STAFFING)
      if (fixed) constant += reader.points.get('n/a') ?? 0
      else readers.push(reader)
    }
    entry = { rows, readers, constant }
    cached.byType.set(type, entry)
  }
  return entry
}

export function typeRows(part: { rows: LayerRow[] }, answers: Answers): LayerRow[] {
  return typeEntry(part, answers).rows
}

/** The table's points for these answers: each way of reading an answer read once (the same sum as row by row). */
export function tableTotal(part: { rows: LayerRow[] }, answers: Answers): number {
  const entry = typeEntry(part, answers)
  let total = entry.constant
  for (const reader of entry.readers) total += reader.points.get(readAnswer(reader.row, answers)) ?? 0
  return total
}

/** One score's fitted value from the scorecard's own (`base`) and the table. */
export function fittedScore(layer: ScoreLayer, score: ScoreName, answers: Answers, base: number): number {
  const part = layer.scores[score]
  const { intercept, scale } = layerAffine(layer, score, answers)
  let value = intercept + scale * base
  value += tableTotal(part, answers)
  for (const group of destackGroups({ rows: typeRows(part, answers) }, answers)) value += group.points
  return value
}

/**
 * 9.76.0, one matter counts once (a fairness rule; the coordinator's approval of the goal agent's proposal, 2026-10-18): the
 * Org Health finding questions can all describe one matter (its legal severity, status and seriousness, a regulator's action,
 * the press, the workplace), and a large employer's one matter then cost it in each of them. When several of these questions
 * cite the same evidence item, a score's layer counts the matter's cost once, at the question where it costs most: what the
 * others cost against nothing found is added back (python/experiments/2026-10-18_goal_agent_destack_vs_temper.ipynb,
 * 2026-10-18_goal_agent2_destack_by_matter.ipynb). legal_pattern is left out: a pattern is a count of several matters, never
 * the one matter an item describes (a list or roundup it cites holds separate matters). Only the layer's rows are de-stacked;
 * the scorecard's own base is not.
 * 9.102.0 (the owner's ruling of 2026-10-22: "we can cap single lawsuit findings if that improves the score"): the same item
 * cited by legal_pattern at `isolated` (one matter, not a count) or by Impact's matter_tie joins the matter, so a single
 * lawsuit costs once across legal_severity, legal_status, allegation_gravity, legal_pattern and matter_tie, at its costliest
 * question (it still costs that much: findings always cost). Staged on 9.101.0's layer: whole hidden fair +0.0013, judge part
 * +0.0015, every group up (python/experiments/lagging_2026_10_22/legalcap.py).
 * Python mirror: tools/layer_refit.destacked (the refit's features).
 */
export const DESTACK_CLEAN: Readonly<Record<string, string>> = {
  legal_severity: 'none_found', legal_status: 'no_issue', allegation_gravity: 'unknown',
  regulatory_enforcement: 'none_found', public_controversies: 'none_found', worker_protection: 'none_found',
  legal_pattern: 'none', matter_tie: '~absent',
}
/** 9.102.0: the part a de-stacked question lives in (Org Health's unless named), and the levels at which it joins a matter. */
export const DESTACK_PART: Readonly<Record<string, 'audit' | 'impact'>> = { matter_tie: 'impact' }
export const DESTACK_ONLY: Readonly<Record<string, readonly string[]>> = { legal_pattern: ['isolated'] }

/**
 * 9.101.1: answers whose change moves a score by more than their own table rows (a matter counted once across the finding
 * questions, the clean record): the tray scores another level of these again rather than adding its table's shift.
 */
export const INTERACTING_FIELDS: ReadonlySet<string> = new Set([...Object.keys(DESTACK_CLEAN), 'harm_to_people_served'])

/**
 * 9.116.0: the answers a row's `when` reads (a two-field row: one answer's level counted only while another holds a given
 * level). Changing such an answer moves another question's rows too, so the tray scores its other levels again, as it does
 * INTERACTING_FIELDS.
 */
export function whenFields(layer: ScoreLayer): Set<string> {
  const out = new Set<string>()
  for (const part of Object.values(layer.scores)) for (const row of part.rows) if (row.when) out.add(row.when.field)
  return out
}

/** A matter cited by several finding questions: the item, the questions citing it, the one whose cost counts, and the points added back. */
export interface DestackGroup { item: string; fields: string[]; kept: string; points: number }

/** What one finding question's rows in this score cost against its nothing-found level (0 when it costs nothing). */
function findingCost(part: { rows: LayerRow[] }, answers: Answers, field: string, clean: string): number {
  const where = DESTACK_PART[field] ?? 'audit'
  const holder = { ...((answers?.[where] ?? {}) as Record<string, unknown>) }
  const rows = part.rows.filter((row) => row.field === field && (row.part ?? 'audit') === where)
  if (rows.length === 0) return 0
  if (clean === '~absent') delete holder[field]
  else holder[field] = clean
  const asClean = { ...answers, [where]: holder } as Answers
  let now = 0
  let ifClean = 0
  for (const row of rows) {
    if (row.levels.includes(layerValue(row, answers))) now += row.points
    if (row.levels.includes(layerValue(row, asClean))) ifClean += row.points
  }
  return Math.max(0, ifClean - now)
}

/** The matters this score's layer counts once (DESTACK_CLEAN): a group for each item two or more finding questions cite. */
export function destackGroups(part: { rows: LayerRow[] }, answers: Answers): DestackGroup[] {
  const byItem = new Map<string, Array<{ field: string; cost: number }>>()
  for (const [field, clean] of Object.entries(DESTACK_CLEAN)) {
    const holder = (answers?.[DESTACK_PART[field] ?? 'audit'] ?? {}) as Record<string, unknown>
    const value = holder[field]
    const source = holder[`${field}_source`]
    if (DESTACK_ONLY[field] && !DESTACK_ONLY[field].includes(String(value))) continue
    if (value === undefined || value === null || source === undefined || source === null || String(value) === clean) continue
    const cost = findingCost(part, answers, field, clean)
    if (cost <= 0) continue
    const item = String(source)
    byItem.set(item, [...(byItem.get(item) ?? []), { field, cost }])
  }
  const out: DestackGroup[] = []
  for (const [item, costs] of byItem) {
    if (costs.length < 2) continue
    const kept = costs.reduce((best, c) => (c.cost > best.cost ? c : best), costs[0])
    out.push({ item, fields: costs.map((c) => c.field), kept: kept.field, points: costs.reduce((sum, c) => sum + c.cost, 0) - kept.cost })
  }
  return out
}

/** The three shown scores (unclamped) and the overall, from the scorecard's own scores. */
export function layeredScores(layer: ScoreLayer, answers: Answers, base: Record<ScoreName, number>):
  Record<ScoreName, number> & { overall: number; overallPoints: number } {
  const fitted = {} as Record<ScoreName, number>
  for (const score of Object.keys(layer.scores) as ScoreName[]) fitted[score] = fittedScore(layer, score, answers, base[score])
  const points = overallPoints(layer, answers).total
  const weights = layer.weights
  const total = (Object.keys(fitted) as ScoreName[]).reduce((sum, score) => sum + weights[score] * fitted[score], 0)
    / (Object.keys(fitted) as ScoreName[]).reduce((sum, score) => sum + weights[score], 0)
  const carried = layer.overall.carriedBy
  return { ...fitted, [carried]: fitted[carried] + layer.overall.factor * points, overall: total + points, overallPoints: points }
}

// ── What the server reads from a prompt for the layer (vibe_server.posted_pay_share / venture_round) ──────────────────────
const PAY_LINE = /Pay on its job ads:[^\n]*?(\d+) of the (\d+) job ads/
const VENTURE = /\bventure[- ](?:backed|capital)\b|\bSeries [A-F]\b|\bseed (?:round|funding)\b/i
const VENTURE_SECTIONS = ['What the employer is', 'Public records', "This site's measures and official filings"]

/** The share of its job ads that post pay, from the prompt's own-data line ("Pay on its job ads: 14 of the 15 job ads"). */
export function postedPayShare(prompt: string): number | null {
  const match = PAY_LINE.exec(prompt ?? '')
  return match && Number(match[2]) > 0 ? Number(match[1]) / Number(match[2]) : null
}

/** 'yes' when the description, public records or filings name a venture round (vibe_extras_15a740.VENTURE_PATTERN). */
export function ventureRound(prompt: string): 'yes' | 'no' {
  const start = (prompt ?? '').indexOf('## Research evidence')
  if (start === -1) return 'no'
  const kept: string[] = []
  let on = false
  for (const line of prompt.slice(start).split('\n')) {
    if (line.startsWith('### ')) {
      on = VENTURE_SECTIONS.some((section) => line.slice(4).trim().startsWith(section))
      continue
    }
    if (on && line.trim()) kept.push([...line].slice(0, 700).join(''))
  }
  return VENTURE.test(kept.join('\n')) ? 'yes' : 'no'
}

// ── The layer in the tray (CompanyScorecard.explainScorecard / scorecardMatrix) ───────────────────────────────────────────
// A score's breakdown stays a sum of a start and shares of 0 or more: each question's share is the scorecard's own share times
// the table's scale plus what its answer earns in the table above the question's lowest answer; a table question the breakdown
// has no step for gets one (a level read by hand, a band of the staff's ratings, the share of its ads posting pay); the
// intercept, the scale's part of the start and each question's lowest table points go into the start. A question this kind of
// employer isn't asked (`none`, `n/a`) adds its points to the start and shows no row.

/** The tray's words for the layer's own questions (layer.json `labels`). */
export interface LayerLabels {
  /** askedOf: the kind of employer a question is asked of ("staffing firms"); the tray marks it not relevant for the rest. */
  /** medals (9.75.0): a level's medal fixed by name where its share of the question's best would understate it (product_purpose's Titanium). */
  questions: Record<string, { label: string; ask: string; names: Record<string, string>; details?: Record<string, string>; askedOf?: string; medals?: Record<string, number> }>
}

export const NOT_ASKED = new Set(['none', 'n/a'])
const MEDAL_NAMES = ['Baseline', 'Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium', 'Diamond']   // 9.90.0: Diamond

/** A table question's key in the tray: the answer it reads (its field), or the band's name. */
export function rowKey(row: LayerRow): string {
  // 9.101.1: a typed row reads its answer as a plain row does, so it belongs to that question's table (until then each
  // typed row was a question of its own name, its points in the start, and the tray ranked a question's levels by its plain
  // rows alone: a level could show a higher medal and earn less).
  return row.derived && row.derived !== 'typed' ? row.question : row.field!
}

/**
 * 9.100.1 (the owner, 2026-10-22: the medals tray didn't match the employer's score): whether a row counts for this employer at
 * all, as fittedScore reads it. A row typed `onlyType` for another kind of employer, or whose `when` doesn't hold, earns it
 * nothing whatever its answer; the tray's tables must leave such rows out, or a question's plain and typed rows (and a band's
 * rows typed for other kinds, which share its name) are pooled and the breakdown stops adding up to the score.
 */
export function rowApplies(row: LayerRow, answers: Answers): boolean {
  if (row.onlyType && organisationType(answers) !== row.onlyType) return false
  // 9.101.0: a question not asked of the type counts nothing for it (the type alone decides, never an answer).
  if (!askedOfType(row.field, organisationType(answers))) return false
  if (row.when) {
    const holder = answers?.[row.when.part]
    const given = holder && Object.prototype.hasOwnProperty.call(holder, row.when.field) ? holder[row.when.field] : undefined
    const text = given === undefined || given === null ? row.when.missing ?? 'missing' : asText(given)
    if (!row.when.levels.includes(text)) return false
  }
  return true
}

/**
 * 9.101.0: a staffing firm's own table rows (its size, its posted-pay and rating bands): asked of staffing firms alone. For
 * every other employer they read `n/a`, whose points (the same for all of them) the tray puts in the start, unlisted.
 */
export function staffingOnlyRow(row: LayerRow): boolean {
  return Boolean(row.staffingOnly) || row.derived === 'staffingSize'
}

export function isStaffing(answers: Answers): boolean {
  return organisationType(answers) === STAFFING
}

/** Each table question of a score: its key, its rows, and every value its rows name (the rest earn 0); with `answers`, only the
 *  rows that count for that employer (rowApplies). */
export function layerQuestions(layer: ScoreLayer, score: ScoreName, answers?: Answers): Map<string, { rows: LayerRow[]; values: string[] }> {
  const out = new Map<string, { rows: LayerRow[]; values: string[] }>()
  for (const row of answers === undefined ? layer.scores[score].rows : typeRows(layer.scores[score], answers)) {
    if (answers !== undefined && !rowApplies(row, answers)) continue
    const key = rowKey(row)
    const entry = out.get(key) ?? { rows: [], values: [] }
    entry.rows.push(row)
    for (const level of row.levels) if (!entry.values.includes(level)) entry.values.push(level)
    out.set(key, entry)
  }
  return out
}

/** What a value earns in a question's rows (a rare level as the level it counts as: the rows' `map`). */
export function tablePoints(rows: LayerRow[], value: string): number {
  // 9.101.1: each row through its own map, as layerValue reads it (a question's plain and typed rows can map a rare level
  // differently; the first row's map for all of them put a level's tray points apart from what it earns).
  return rows.reduce((sum, row) => sum + (row.levels.includes(row.map?.[value] ?? value) ? row.points : 0), 0)
}

/**
 * 9.101.1: the floor a question's tray points count from for these answers: its lowest named level's, or what the
 * employer's own answer earns when that is lower (an unanswered question's rows each read their own default, which can sum
 * below every named level, and its share would have shown below 0).
 */
export function questionLow(rows: LayerRow[], values: string[], answers: Answers): number {
  const own = rows.reduce((sum, row) => sum + (row.levels.includes(layerValue(row, answers)) ? row.points : 0), 0)
  return Math.min(lowestPoints(rows, values), own)
}

/** A question's lowest table points over the values it names and any other (0). */
export function lowestPoints(rows: LayerRow[], values: string[]): number {
  return Math.min(0, ...values.map((value) => tablePoints(rows, value)))
}

/** A medal for a new row's level by its share of the question's best (39's 9.18.0 tiers): Baseline at 0, Bronze under a third, Silver under two thirds, Gold above. */
export function shareMedal(points: number, top: number): number {
  if (points <= 1e-9 || top <= 1e-9) return 0
  const share = points / top
  return share < 1 / 3 ? 1 : share < 2 / 3 ? 2 : 3
}
