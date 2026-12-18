/**
 * Guardrails batch 3, medal purity (the owner, 2026-10-25: "as much data integrity as possible ... server-stopping asserts"). Registered in
 * DevGuardrails.guardrailReport (the dev start's exit 1 and `npm run scoring-versions -- report`); the config-level ones (M1-M3, M6-M8, M11
 * static, M12) also stop the PRODUCTION start (ConfigGuardrails.refuseLaunchOnConfigFailure). guardrails.md ("Batch 3") is the whole design.
 *
 *   M1  one baseline          per organisation type and medal or finding question, exactly one level is the Baseline (medal 0); number-band and context
 *                             questions are left out (ladderClassifier: the numbers-first and option-set checks guard them)
 *   M2  medals in order       a higher medal never scores lower than a lower one (half-steps included); the Baseline is the lowest
 *   M3  unique weights        no two organisation types have identical effective medal-weight vectors
 *   M4  all answered          every evidence-scored employer answers every medal question it is asked
 *   M5  own questions only    the type's questions are present, and no answer holds another type's question
 *   M6  no worthless medal    per type and medal question, at least one level earns more than 0
 *   M7  no accusations        the tray's level names, descriptions and thresholds use no accusatory word (the shared wrongdoing terms too, N3)
 *   M8  long descriptions     every medal question and every level shown has a description of at least MIN characters
 *   M9  no orphan citations   every cited marker resolves to a source; every passage in the drawer is cited by its answer
 *   M10 cited medals          every non-default level carries a citation
 *   M11 numbers line up       bands, medal points, the balance's arithmetic, the display layer, shown vs computed scores
 *   M12 a ladder of levels    every medal or finding question has at least 2 levels counting the Baseline (a Baseline and one medal is fine)
 *
 * "Medal question": a row of the type's tray (scorecardMatrix of an answer that gives only the type) with at least one level shown as a
 * medal (Bronze ... Diamond); a level is any of its options but the placeholders the layer adds for an unanswered question.
 */
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { categoryBalance } from './CategoryBalanceLayer.js'
import { loadScorecardConfig, scorecardConfigDir, scorecardMatrix, SCORE_NAMES, type ScoreName, type ScorecardConfig } from './CompanyScorecard.js'
import { askedQuestions, conditionsByField, type GuardrailCheck, type StoredAnswer } from './DevGuardrails.js'
import { getTypeQuestions, type TypeQuestions } from './ScoreLayer.js'
import { loadSummaryTerms } from './SummaryFlags.js'
import { threshold } from './GuardrailThresholds.js'

export const EXAMPLES = 20
export const MEDAL_NAMES = ['Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium', 'Diamond']
/** M8: the shortest description (characters) a medal question's ask and a level's detail plus threshold may have: the thresholds
 * medal_question_min_chars and medal_level_min_chars (GuardrailThresholds.ts). */
const EPS = 1e-6

/** A failing key with its detail: written to python/experiments/guardrails_batch3/out/<check>.tsv. */
export type Failing = Array<[key: string, detail: string]>
export interface BatchResult { check: GuardrailCheck; failing: Failing }

export const topExamples = (items: string[], n = EXAMPLES) => (items.length > n ? `${items.slice(0, n).join('; ')}; ... (${items.length})` : items.join('; '))

/** The check from its failing list: ok when empty; counts, 20 examples and the fix when not. */
export function verdict(name: string, failing: Failing, okSummary: string, failSummary: string, fix: string, lines: string[] = []): BatchResult {
  const ok = failing.length === 0
  return {
    failing,
    check: {
      name, ok, summary: ok ? okSummary : failSummary,
      lines: ok ? lines : [...lines, `examples: ${topExamples(failing.map(([key, detail]) => (detail ? `${key} (${detail})` : key)))}`],
      ...(ok ? {} : { fix }),
    },
  }
}

// ── The type trays ─────────────────────────────────────────────────────────────────────────────────────────────────────
const PLACEHOLDERS = new Set(['~absent', 'missing', 'none', 'n/a', 'unknown'])
const isMedalName = (name: string) => MEDAL_NAMES.includes(name.replace(/ \d$/, ''))

export interface LadderOption { value: string; name: string; detail: string; threshold: string; medal: number; points: number; score?: number }
export interface Ladder { type: string; part: ScoreName; key: string; label: string; ask: string; options: LadderOption[] }

let ladderCache: { config: ScorecardConfig; types: TypeQuestions | null; ladders: Ladder[] } | null = null

/** Every medal question of every organisation type's tray, read from the live configuration (cached per loaded configuration). */
export function medalLadders(config: ScorecardConfig = loadScorecardConfig(), typeQuestions: TypeQuestions | null = getTypeQuestions()): Ladder[] {
  if (ladderCache && ladderCache.config === config && ladderCache.types === typeQuestions) return ladderCache.ladders
  const ladders: Ladder[] = []
  for (const type of Object.keys(typeQuestions?.types ?? {})) {
    const matrix = scorecardMatrix(config, { audit: {}, qualityOfLife: {}, impact: { organisation_type: type } }, [])
    for (const part of SCORE_NAMES) {
      for (const row of matrix[part].rows) {
        if (row.kind !== 'choice') continue
        const options = row.options.filter((o) => typeof o.medal === 'number' && !PLACEHOLDERS.has(o.value) && o.value !== config.unknown)
        if (!options.some((o) => isMedalName(o.name))) continue
        ladders.push({
          type, part, key: row.key, label: row.label, ask: row.ask,
          options: options.map((o) => ({ value: o.value, name: o.name, detail: o.detail ?? '', threshold: o.threshold ?? '', medal: o.medal!, points: o.points, ...(o.score === undefined ? {} : { score: o.score }) })),
        })
      }
    }
  }
  ladderCache = { config, types: typeQuestions, ladders }
  return ladders
}

const cell = (l: Ladder) => `${l.type}/${l.part}/${l.key}`

// ── which ladders M1 and M12 count (the owner, 2026-10-25: "option 1 for sure") ──────────────────────────────────────────
// M1 and M12 cover the real medal questions and the finding questions. Two kinds are exempt, each guarded by its own check:
//   number_band  a question whose level is set from a number band (its layer rows are derived `band` or `staffingSize`: review
//                rating, CEO approval, recommend share, posted pay, staffing rating and size): the numbers-first checks guard it.
//   context      a descriptive question (its label is in layer.json, neither a medal question nor a finding): the option-set check
//                guards its values. The six context questions the owner counts (COUNTED_CONTEXT, 2026-10-25) are medals.
// A medal question is one of scorecard.json's medals.questions (kind `medal`) or a question scaledBy scales (depth_of_need).
// A finding question is one the config marks as a finding: a nothing-found level (checks.nothingFound), a penalty (penalties), the
// gravity question, the legal cluster, or an implied level; FINDING_QUESTIONS_EXTRA lists the rest with their reasons.
// A key the config doesn't know is counted (the checks stay strict unless the config says a question is exempt).
export type LadderClass = 'medal' | 'finding' | 'number_band' | 'context'

/** Findings the config does not mark as findings; each one's lower levels cost points, so it is counted as a finding. */
export const FINDING_QUESTIONS_EXTRA: Record<string, string> = {
  posting_legitimacy: 'a posting that does not match its employer: minor doubts, ghost or stale and scam all cost points',
  funded_fraud: 'a fraud finding: a systemic pattern costs points',
  harmful_business: 'a harmful business: its core costs 40 points, its ties 8',
  hospital_quality_rating: 'a below-standard rating costs points',
}

/** The context questions the owner counts as medals (2026-10-25). */
export const COUNTED_CONTEXT = ['care_owners', 'agency_standing', 'change_delivered_per_person', 'early_stage_climate_technology', 'iucn_member_or_red_list_work', 'public_beyond_members']

/** Classifies a ladder's question key by the live configuration (see above). Unknown keys are `medal` (counted). */
export function ladderClassifier(config: ScorecardConfig = loadScorecardConfig()): (key: string) => LadderClass {
  const medal = new Set<string>([
    ...(config.medals?.questions ?? []).map((q) => q.key),
    ...Object.values(config.questions).flat().filter((q) => q.kind === 'medal').map((q) => q.key),
    ...Object.keys(config.scaledBy ?? {}),
  ])
  const finding = new Set<string>([
    ...Object.keys(FINDING_QUESTIONS_EXTRA),
    ...Object.keys(config.checks?.nothingFound ?? {}),
    ...(config.penalties ?? []).flatMap((p) => Object.keys(p.when ?? {})),
    ...(config.gravity?.question ? [config.gravity.question] : []),
    ...(config.legalCluster?.questions ?? []),
    ...(config.impliedLevels ?? []).map((rule) => rule.key),
  ])
  const band = new Set<string>()
  for (const score of SCORE_NAMES) for (const row of config.layer?.scores[score]?.rows ?? []) {
    if ((row.derived === 'band' || row.derived === 'staffingSize') && row.question) band.add(row.question)
  }
  const labelled = new Set(Object.keys(config.layer?.labels?.questions ?? {}))
  // 2026-10-25 (the owner: "Yes, count them as medals"): the six context questions the owner named whose tray shows an earning
  // medal are counted as medals. Their earning levels are read from the live tray (medalLadders), so the list stays honest.
  // The other context questions that earn a medal are not counted yet (guardrails.md: owner to decide).
  const earning = new Set<string>()
  for (const l of medalLadders(config)) {
    if (!COUNTED_CONTEXT.includes(l.key) || medal.has(l.key) || finding.has(l.key) || band.has(l.key) || !labelled.has(l.key)) continue
    if (l.options.some((o) => o.medal > 0 && o.points > EPS)) earning.add(l.key)
  }
  return (key) => {
    if (band.has(key) && !medal.has(key)) return 'number_band'
    if (medal.has(key) || earning.has(key)) return 'medal'
    if (finding.has(key)) return 'finding'
    if (labelled.has(key)) return 'context'
    return 'medal'
  }
}

/** The ladders M1 and M12 count, and how many of each kind they leave out. */
export function countedLadders(ladders: readonly Ladder[], classify = ladderClassifier()): { counted: Ladder[]; exempt: Record<'number_band' | 'context', number> } {
  const exempt = { number_band: 0, context: 0 }
  const counted: Ladder[] = []
  for (const l of ladders) {
    const kind = classify(l.key)
    if (kind === 'number_band' || kind === 'context') exempt[kind] += 1
    else counted.push(l)
  }
  return { counted, exempt }
}

const exemptNote = (exempt: Record<'number_band' | 'context', number>) => `${exempt.number_band} number-band and ${exempt.context} context questions left out (guarded by the numbers-first and option-set checks)`

// ── M1: one baseline ───────────────────────────────────────────────────────────────────────────────────────────────────
export function oneBaselineCheck(ladders: readonly Ladder[], classify = ladderClassifier()): BatchResult {
  const { counted, exempt } = countedLadders(ladders, classify)
  const failing: Failing = []
  for (const l of counted) {
    const baselines = l.options.filter((o) => o.medal === 0)
    if (baselines.length !== 1) failing.push([cell(l), `${baselines.length} baseline levels${baselines.length ? ` (${baselines.map((o) => o.value).join(', ')})` : ''}`])
  }
  return verdict('M1 one baseline', failing, `${counted.length} medal and finding questions across the types each have exactly one Baseline (${exemptNote(exempt)}).`,
    `${failing.length} of ${counted.length} medal and finding questions (type/score/question) do not have exactly one Baseline level (${failing.filter((f) => f[1].startsWith('0')).length} none, ${failing.filter((f) => !f[1].startsWith('0')).length} several); ${exemptNote(exempt)}.`,
    'give the question exactly one level at medal 0 in the layer/tray wording (the lowest level; every other level a medal): scorecard.json levels and layer.json rows, then python3 python/experiments/tools/order_guard.py apply')
}

// ── M2: higher medals never score lower ────────────────────────────────────────────────────────────────────────────────
const halfStep = (value: string) => (/_2$/.test(value) ? 1 : 0)
export function medalOrderCheck(ladders: readonly Ladder[]): BatchResult {
  const failing: Failing = []
  for (const l of ladders) {
    const bad: string[] = []
    for (const field of ['points', 'score'] as const) {
      const opts = l.options.filter((o) => o[field] !== undefined)
      for (const a of opts) {
        for (const b of opts) {
          const higher = a.medal > b.medal || (a.medal === b.medal && a.value !== b.value && a.value === `${b.value}_2`)
          if (higher && (a[field] as number) < (b[field] as number) - EPS) bad.push(`${a.value} (${a.name}) ${field} ${(a[field] as number).toFixed(2)} < ${b.value} (${b.name}) ${(b[field] as number).toFixed(2)}`)
        }
      }
      const base = opts.filter((o) => o.medal === 0)
      const lowest = Math.min(...opts.map((o) => o[field] as number))
      for (const o of base) if ((o[field] as number) > lowest + EPS) bad.push(`Baseline ${o.value} ${field} ${(o[field] as number).toFixed(2)} is above the lowest ${lowest.toFixed(2)}`)
    }
    if (bad.length > 0) failing.push([cell(l), bad.slice(0, 2).join(' | ')])
  }
  return verdict('M2 medals in order', failing, `${ladders.length} medal questions: no higher medal scores lower than a lower one, the Baseline is the lowest (tray points and the score each level would give, typed rows and half-steps included).`,
    `${failing.length} of ${ladders.length} medal questions have a higher medal scoring lower than a lower one, or a Baseline above another level.`,
    'python3 python/experiments/tools/order_guard.py apply (strips and re-guards the three layers, then closes on measured scores); check with python/experiments/tools/medal_audit.py')
}

// ── M3: each type has its own weights ──────────────────────────────────────────────────────────────────────────────────
export function typeVectors(ladders: readonly Ladder[]): Map<string, string> {
  const byType = new Map<string, string[]>()
  for (const l of ladders) {
    const list = byType.get(l.type) ?? []
    for (const o of l.options) list.push(`${l.part}.${l.key}.${o.value}=${o.points.toFixed(2)}`)
    byType.set(l.type, list)
  }
  return new Map([...byType].map(([type, list]) => [type, createHash('sha1').update(list.sort().join('|')).digest('hex').slice(0, 12)]))
}

export function uniqueWeightsCheck(ladders: readonly Ladder[]): BatchResult {
  const vectors = typeVectors(ladders)
  const groups = new Map<string, string[]>()
  for (const [type, hash] of vectors) groups.set(hash, [...(groups.get(hash) ?? []), type])
  const failing: Failing = []
  for (const types of groups.values()) {
    if (types.length < 2) continue
    for (let i = 0; i < types.length; i++) for (let j = i + 1; j < types.length; j++) failing.push([`${types[i]} = ${types[j]}`, 'identical medal weights'])
  }
  const colliding = new Set(failing.flatMap(([pair]) => pair.split(' = ')))
  return verdict('M3 unique type weights', failing, `${vectors.size} organisation types each have their own medal weights.`,
    `${failing.length} pairs of organisation types share identical effective medal weights (${colliding.size} of ${vectors.size} types involved).`,
    'give each type its own typed rows / typed affine (layer.json scores.*.typed, rows with onlyType) by a per-category refit (python/experiments/tools/type_refit.py); owner: types sharing pooled points collide',
    [`${groups.size} distinct weight vectors for ${vectors.size} types`])
}

// ── M6: no medal question worth nothing ────────────────────────────────────────────────────────────────────────────────
export function worthSomethingCheck(ladders: readonly Ladder[]): BatchResult {
  const failing: Failing = []
  for (const l of ladders) if (!l.options.some((o) => o.medal > 0 && o.points > EPS)) failing.push([cell(l), 'every medal level earns 0'])
  return verdict('M6 no worthless medal question', failing, `${ladders.length} medal questions each have a level that earns more than 0.`,
    `${failing.length} of ${ladders.length} medal questions have every medal level worth 0.`,
    'a question whose medals all score 0 is a bug: give its levels points (layer rows) or take the question out of that type\'s tray (type_questions.json)')
}

// ── M12: a ladder of at least two levels ──────────────────────────────────────────────────────────────────────────────
// The owner (2026-10-25): "1 medal + 1 baseline is fine. That counts as 2 which is over the limit of 1". So the levels are counted
// with the Baseline (medal 0): a ladder needs at least 2 levels, i.e. a Baseline and at least one medal, and one level fails.
export function ladderLengthCheck(ladders: readonly Ladder[], classify = ladderClassifier()): BatchResult {
  const { counted, exempt } = countedLadders(ladders, classify)
  const failing: Failing = []
  for (const l of counted) {
    const levels = new Set(l.options.map((o) => o.medal))
    if (levels.size < 2) failing.push([cell(l), `${levels.size} level${levels.size === 1 ? '' : 's'} (counting the Baseline)`])
  }
  return verdict('M12 at least two levels', failing, `${counted.length} medal and finding questions each have at least 2 levels counting the Baseline (${exemptNote(exempt)}).`,
    `${failing.length} of ${counted.length} medal and finding questions have only one level (counting the Baseline); ${exemptNote(exempt)}.`,
    'the owner (2026-10-25): "medal categories should never have only 1 medal"; a Baseline plus one medal is fine. Add a level to the question (scorecard.json levels, layer rows, tray_wording.json) or drop it from the tray')
}

// ── M7: no accusatory language ─────────────────────────────────────────────────────────────────────────────────────────
// ScorecardWording.test.ts's list, with the words an accusation would use; applied to the tray's own words (level names,
// descriptions, thresholds), never to cited facts in summaries.
export const ACCUSATORY = new RegExp('\\b(' + [
  'fraud\\w*', 'exploit\\w*', 'toxic', 'abus\\w*', 'lack\\w*', 'fail\\w*', 'scam\\w*', 'misconduct', 'penalt\\w*', 'red flags?', 'violat\\w*',
  'harass\\w*', 'retaliat\\w*', 'bully\\w*', 'deceptive', 'predatory', 'criminal\\w*', 'burnout', 'deaths?', 'negative', 'unsafe', 'withheld',
  'hostile', 'misclassification', 'guilty', 'corrupt\\w*', 'liars?', 'lying', 'crooked', 'cheat\\w*', 'thie(?:f|ves)', 'swindl\\w*', 'illegal\\w*',
  'unlawful\\w*', 'discriminat\\w*', 'shady', 'sham', 'rogue', 'evil', 'dangerous', 'irresponsible',
].join('|') + ')\\b', 'i')
/** A pure absence statement ("No criminal cases found in web search") accuses no one, whatever it names. */
export const ABSENCE = /^(?:(?:Bronze|Silver|Gold|Platinum|Titanium|Diamond)(?: \d)? · )?(?:No|Nothing|None)\b[^.]*\b(?:found|shown|seen|reported)\b[^.]*\.?$|^(?:no|nothing|none)\b[^.]*\b(?:was|were)\b[^.]*\bfound\b[^.]*\.?$/i
/**
 * N3's shared terms (2026-10-25): the wrongdoing_language terms of server/data/summary_flag_terms.json, the same words the summary
 * yellow flags search for, added to the list above (its own list stays: "lack", "failed", "negative" are not wrongdoing words but
 * still accuse a medal's wording). Read once from the shared file; an unreadable file leaves the list above alone.
 */
const sharedWrongdoing = (() => {
  try {
    return loadSummaryTerms().wrongdoing
  } catch {
    return null
  }
})()
export const accusatory = (text: string) => (ACCUSATORY.test(text) || Boolean(sharedWrongdoing?.test(text))) && !ABSENCE.test(text.trim())

export function wordingTexts(ladders: readonly Ladder[], wordingFile = path.join(safeConfigDir(), 'tray_wording.json')): Array<[where: string, text: string]> {
  const seen = new Set<string>()
  const out: Array<[string, string]> = []
  const add = (where: string, text: string | undefined) => {
    const clean = String(text ?? '').trim()
    if (!clean || seen.has(clean)) return
    seen.add(clean)
    out.push([where, clean])
  }
  for (const l of ladders) for (const o of l.options) {
    add(`${l.key}.${o.value} name`, o.name)
    add(`${l.key}.${o.value} description`, o.detail)
    add(`${l.key}.${o.value} threshold`, o.threshold)
  }
  try {
    const q = (JSON.parse(readFileSync(wordingFile, 'utf8')) as { questions?: Record<string, { names?: Record<string, string>; details?: Record<string, string>; levels?: Record<string, string> }> }).questions ?? {}
    for (const [key, w] of Object.entries(q)) for (const field of ['names', 'details', 'levels'] as const) for (const [level, text] of Object.entries(w[field] ?? {})) add(`tray_wording ${key}.${level} ${field}`, text)
  } catch { /* a missing wording file is M8/M20's finding */ }
  return out
}

function safeConfigDir(): string {
  try {
    return scorecardConfigDir()
  } catch {
    return ''
  }
}

export function accusatoryCheck(ladders: readonly Ladder[], wordingFile?: string): BatchResult {
  const texts = wordingTexts(ladders, wordingFile)
  const failing: Failing = texts.filter(([, text]) => accusatory(text)).map(([where, text]) => [where, text.slice(0, 110)])
  return verdict('M7 no accusatory language', failing, `${texts.length} distinct tray words (level names, descriptions, thresholds, wording file) use no accusatory word.`,
    `${failing.length} of ${texts.length} distinct tray words use an accusatory word (levels are named for what was NOT found).`,
    'rewrite in the "No x found in web search" form in server/prompts/company_ai_v8/tray_wording.json (scoringGuide.md, the owner\'s 2026-10-18 rule); applyTrayWording lays it over the labels')
}

// ── M8: long descriptions ──────────────────────────────────────────────────────────────────────────────────────────────
export function longDescriptionsCheck(ladders: readonly Ladder[]): BatchResult {
  const questions = new Map<string, { ask: string; types: Set<string> }>()
  const levels = new Map<string, { text: string; types: Set<string> }>()
  for (const l of ladders) {
    const q = questions.get(`${l.part}.${l.key}`) ?? { ask: l.ask, types: new Set<string>() }
    q.types.add(l.type)
    questions.set(`${l.part}.${l.key}`, q)
    for (const o of l.options) {
      const k = `${l.part}.${l.key}.${o.value}`
      const e = levels.get(k) ?? { text: `${o.detail} ${o.threshold}`.trim(), types: new Set<string>() }
      e.types.add(l.type)
      levels.set(k, e)
    }
  }
  const failing: Failing = []
  const MIN_QUESTION_DESCRIPTION = threshold('medal_question_min_chars')
  const MIN_LEVEL_DESCRIPTION = threshold('medal_level_min_chars')
  for (const [k, q] of questions) if (q.ask.trim().length < MIN_QUESTION_DESCRIPTION) failing.push([`question ${k}`, `${q.ask.trim().length} chars in ${q.types.size} types`])
  for (const [k, e] of levels) if (e.text.length < MIN_LEVEL_DESCRIPTION) failing.push([`level ${k}`, `${e.text.length} chars in ${e.types.size} types`])
  return verdict('M8 long descriptions', failing, `${questions.size} medal questions and ${levels.size} levels each have a description of ${MIN_LEVEL_DESCRIPTION}+ characters.`,
    `${failing.length} descriptions are under ${MIN_QUESTION_DESCRIPTION} characters (${failing.filter((f) => f[0].startsWith('question')).length} of ${questions.size} questions' asks, ${failing.filter((f) => f[0].startsWith('level')).length} of ${levels.size} levels' detail plus threshold).`,
    'write richer sub text for the question (ask) and each level (details) in tray_wording.json; the minimum is the threshold medal_question_min_chars / medal_level_min_chars (guardrail_thresholds table, GuardrailThresholds.ts)')
}

// ── M11 (static): numbers that are compared or shown together ─────────────────────────────────────────────────────────
function readJson<T>(file: string): T | null {
  try {
    return existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as T) : null
  } catch {
    return null
  }
}

const descending = (values: number[]) => values.every((v, i) => i === 0 || v < values[i - 1])
const ascending = (values: number[]) => values.every((v, i) => i === 0 || v > values[i - 1])

/**
 * The numeric comparisons that live in the configuration, checked against each other:
 *   1 number_bands.json size bands = accuracy_rules.json sizeBands; reach floors equal; pay bands descending; band thresholds ordered
 *   2 sentiment and review bands ascend with their level's goodness
 *   3 scorecard.json medals block: points fall with the medal in every question; the none-found level scores 0 (or the lowest)
 *   4 category balance: each type's / purpose category's points = (target - median) * n / (n + k), rounded
 *   5 display layer: the knots ascend on both axes
 *   6 layer weights positive; every typePoints / typed key is a configured type
 */
export function numbersLineUpStatic(config: ScorecardConfig = loadScorecardConfig(), dir = safeConfigDir()): { failing: Failing; compared: string[] } {
  const failing: Failing = []
  const compared: string[] = []
  const add = (key: string, detail: string) => failing.push([key, detail])
  const bands = readJson<any>(path.join(path.dirname(new URL(import.meta.url).pathname), 'number_bands.json'))
  const rules = readJson<any>(path.join(path.dirname(new URL(import.meta.url).pathname), 'accuracy_rules.json'))
  if (bands) {
    compared.push('number_bands size bands vs accuracy_rules sizeBands and the size levels')
    const size: Array<[number, string]> = bands.size?.bands ?? []
    if (!descending(size.map((b) => b[0]))) add('number_bands.size', 'thresholds are not strictly descending')
    if (rules?.figures?.sizeBands && JSON.stringify(rules.figures.sizeBands) !== JSON.stringify(size)) add('number_bands.size', 'differs from accuracy_rules.json figures.sizeBands')
    const sizeLevels = new Set(config.questions.audit.find((q) => q.key === 'organisation_size')?.levels.map((l) => l.name) ?? [])
    for (const [, level] of size) if (sizeLevels.size > 0 && !sizeLevels.has(level)) add('number_bands.size', `${level} is not an organisation_size level`)
    compared.push('number_bands reach floors vs accuracy_rules reachFloors and the medal order')
    const floors: Array<[string, number]> = bands.reach?.floors ?? []
    if (!descending(floors.map((f) => f[1]))) add('number_bands.reach', 'floors are not strictly descending')
    if (rules?.figures?.reachFloors && JSON.stringify(rules.figures.reachFloors) !== JSON.stringify(floors)) add('number_bands.reach', 'differs from accuracy_rules.json figures.reachFloors')
    const order = ['bronze', 'silver', 'gold', 'platinum', 'titanium']
    if (JSON.stringify(floors.map((f) => f[0])) !== JSON.stringify([...order].reverse())) add('number_bands.reach', 'floor levels are not titanium..bronze')
    compared.push('number_bands pay bands')
    const pay: Array<[number, string]> = bands.pay?.bands ?? []
    if (!descending(pay.map((b) => b[0]))) add('number_bands.pay', 'thresholds are not strictly descending')
  }
  compared.push('scorecard sentiment/review band thresholds vs level order')
  const sent = config.sentimentBands ?? []
  if (sent.length > 1 && !ascending(sent.map((b) => b.atLeast)) && !descending(sent.map((b) => b.atLeast))) add('scorecard.sentimentBands', 'thresholds are not monotone')
  const medals = config.medals
  if (medals) {
    compared.push('scorecard medals block: points vs medal vs none-found per question')
    for (const q of medals.questions) {
      const lv = q.levels
      for (const a of lv) for (const b of lv) if (a.medal > b.medal && a.points < b.points - EPS) add(`medals.${q.key}`, `${a.name} (${a.points}) < ${b.name} (${b.points})`)
      const none = lv.find((l) => l.name === medals.noneFound)
      if (none && Math.min(...lv.map((l) => l.points)) < none.points - EPS && !lv.some((l) => l.points < 0)) add(`medals.${q.key}`, `${none.name} is not the lowest`)
    }
    if (!(medals.range[0] < medals.base && medals.base < medals.range[1])) add('medals.base', `base ${medals.base} outside range ${medals.range.join('-')}`)
  }
  const balance = categoryBalance()
  if (balance) {
    compared.push('category balance points = (target - median) * n / (n + k)')
    const never = new Set((balance as unknown as { neverLower?: string[] }).neverLower ?? [])
    const expect = (e: { points: number; n?: number; median?: number; categories?: string[] }, name?: string) => {
      if (!e.n || e.median === undefined) return null
      const raw = (balance.target - e.median) * e.n / (e.n + balance.k)
      // A never-lowered category (Climate) is lifted but not lowered.
      return (name && never.has(name)) || (e.categories ?? []).some((c) => never.has(c)) ? Math.max(0, raw) : raw
    }
    for (const [type, e] of Object.entries(balance.types)) {
      const want = expect(e)
      if (want !== null && Math.abs(want - e.points) > threshold('balance_points_tolerance')) add(`balance.types.${type}`, `points ${e.points} but (target-median)*n/(n+k) = ${want.toFixed(2)}`)
    }
    for (const [name, e] of Object.entries(balance.purposeCategories ?? {})) {
      const want = expect(e, name)
      if (want !== null && Math.abs(want - e.points) > threshold('balance_points_tolerance')) add(`balance.purposeCategories.${name}`, `points ${e.points} but (target-median)*n/(n+k) = ${want.toFixed(2)}`)
    }
  }
  const display = readJson<any>(path.join(dir, 'display_layer.json'))
  if (display) {
    compared.push('display layer knots ascend on both axes')
    for (const score of ['audit', 'qualityOfLife', 'impact']) {
      const knots: Array<[number, number]> | undefined = display[score]
      if (!knots) continue
      if (!ascending(knots.map((k) => k[0]))) add(`display_layer.${score}`, 'input knots do not ascend')
      if (knots.some((k, i) => i > 0 && k[1] < knots[i - 1][1])) add(`display_layer.${score}`, 'shown values fall along the knots')
    }
  }
  const types = getTypeQuestions()?.types ?? {}
  if (config.layer) {
    compared.push('layer weights, typePoints and typed keys')
    for (const [score, w] of Object.entries(config.layer.weights)) if (!(w > 0) || !Number.isFinite(w)) add(`layer.weights.${score}`, `weight ${w}`)
    for (const type of Object.keys(config.layer.overall.typePoints)) if (!types[type] && type !== 'none_found') add(`layer.overall.typePoints.${type}`, 'not a configured type')
    for (const score of SCORE_NAMES) for (const type of Object.keys(config.layer.scores[score]?.typed ?? {})) if (!types[type]) add(`layer.scores.${score}.typed.${type}`, 'not a configured type')
  }
  return { failing, compared }
}

export function numbersLineUpCheck(config?: ScorecardConfig): BatchResult {
  const { failing, compared } = numbersLineUpStatic(config)
  return verdict('M11 numbers line up (config)', failing, `${compared.length} numeric comparisons in the configuration agree.`,
    `${failing.length} numeric disagreements in the configuration (${compared.length} comparisons).`,
    'regenerate the file that disagrees from its source: python3 python/number_levels.py export, python/category_balance.py, python/experiments/tools/fit_display_layer.py; then the order guard',
    compared.map((c) => `compared: ${c}`))
}

// ── Answer-level medal checks (one pass over the stored answers) ───────────────────────────────────────────────────────
const NOT_FOUND = new Set(['none_found', 'none', 'unknown', 'no_issue', 'normal', 'consistent', 'steady', 'stable', 'other', 'some', 'standard', 'low_risk',
  'not_shown', 'none_shown', 'other_or_not_shown', 'missing', '~absent'])

type Answers = Record<string, any>
const PARTS: ScoreName[] = ['audit', 'qualityOfLife', 'impact']
const levelText = (v: unknown): string => String((v && typeof v === 'object' && !Array.isArray(v) ? (v as { level?: unknown }).level : v) ?? '')
const present = (answers: Answers, field: string): boolean => PARTS.some((part) => {
  const v = answers?.[part]?.[field]
  return v !== undefined && v !== null
})
const sourceOf = (answers: Answers, part: string, field: string): unknown => answers?.[part]?.[`${field}_source`]
const hasSource = (v: unknown): boolean => (Array.isArray(v) ? v.some((n) => Number.isFinite(Number(n))) : v !== undefined && v !== null && Number.isFinite(Number(v)))
export const sourceNumbers = (v: unknown): number[] => (Array.isArray(v) ? v : [v]).map(Number).filter((n) => Number.isFinite(n))

/** The medal questions of a type that are answer fields (rows with spaces are bands of a number, not answers), by field. */
export function answerFieldsByType(ladders: readonly Ladder[], config: ScorecardConfig, typeQuestions: TypeQuestions | null): Map<string, Set<string>> {
  const questionKeys = new Set<string>(SCORE_NAMES.flatMap((s) => config.questions[s].filter((q) => q.kind !== 'context').map((q) => q.key)))
  const typeFields = new Set<string>(Object.values(typeQuestions?.types ?? {}).flatMap((t) => t.questions))
  const out = new Map<string, Set<string>>()
  for (const l of ladders) {
    if (l.key === 'organisation_type' || l.key.includes(' ')) continue
    if (!questionKeys.has(l.key) && !typeFields.has(l.key)) continue
    const set = out.get(l.type) ?? new Set<string>()
    set.add(l.key)
    out.set(l.type, set)
  }
  return out
}

export interface AnswerScan {
  /** M4 */ unanswered: Failing
  /** M5 */ foreign: Failing
  /** M5 */ typeMissing: Failing
  /** M10 */ uncited: Failing
  /** M9 */ unresolved: Failing
  /** M9 */ orphanPassages: Failing
  /** M9, informational */ researchItems: number
  /** M9, informational */ researchUncited: number
}

export interface MedalScanner {
  add(s: { key: string; answers: Answers; sources: Array<{ n: number; title?: string; url?: string; domain?: string }>; passages?: Record<string, Record<string, string>>; summaries: string[] }): void
  result: AnswerScan
}

const SUMMARY_CITATION = /\[(\d+(?:\s*[,;–-]\s*\d+)*)\]/g

export function summaryMarkers(text: string): number[] {
  const out: number[] = []
  for (const m of text.matchAll(SUMMARY_CITATION)) for (const part of m[1].split(/\s*[,;]\s*/)) {
    const range = part.split(/\s*[–-]\s*/).map(Number)
    if (range.length === 2 && range[1] >= range[0] && range[1] - range[0] < 50) for (let n = range[0]; n <= range[1]; n++) out.push(n)
    else out.push(...range.filter(Number.isFinite))
  }
  return out
}

export function medalScanner(ladders: readonly Ladder[], config: ScorecardConfig = loadScorecardConfig(), typeQuestions: TypeQuestions | null = getTypeQuestions()): MedalScanner {
  const byType = answerFieldsByType(ladders, config, typeQuestions)
  const conditions = conditionsByField(config, typeQuestions)
  const allTypeFields = new Set<string>(Object.values(typeQuestions?.types ?? {}).flatMap((t) => t.questions))
  const citeLevels = new Map<string, Set<string>>()
  for (const s of SCORE_NAMES) for (const q of config.questions[s]) if (q.kind !== 'context') citeLevels.set(q.key, new Set(q.levels.filter((l) => (l as { cite?: boolean }).cite).map((l) => l.name)))
  // A level the type's tray shows as a medal (above the Baseline) is a non-default level; so is any level the scorecard marks `cite`.
  const medalLevels = new Map<string, Map<string, Set<string>>>()
  for (const l of ladders) {
    const byField = medalLevels.get(l.type) ?? new Map<string, Set<string>>()
    const set = byField.get(l.key) ?? new Set<string>()
    for (const o of l.options) if (o.medal > 0) set.add(o.value)
    byField.set(l.key, set)
    medalLevels.set(l.type, byField)
  }
  const result: AnswerScan = { unanswered: [], foreign: [], typeMissing: [], uncited: [], unresolved: [], orphanPassages: [], researchItems: 0, researchUncited: 0 }
  return {
    result,
    add({ key, answers, sources, passages, summaries }) {
      const type = levelText(answers?.impact?.organisation_type)
      const listed = new Set(typeQuestions?.types[type]?.questions ?? [])
      const asked = new Set(askedQuestions(type, answers, typeQuestions, conditions))
      // M4: every medal question the type's tray asks is answered (a level or its default: not missing, not null).
      const missing = [...(byType.get(type) ?? [])].filter((field) => (!allTypeFields.has(field) || asked.has(field)) && !present(answers, field))
      if (missing.length > 0) result.unanswered.push([key, `${type}: ${missing.slice(0, 6).join(', ')}${missing.length > 6 ? ` +${missing.length - 6}` : ''}`])
      // M5: the type's own questions are there (asked ones), and no other type's question is.
      const typeMissing = [...asked].filter((field) => !present(answers, field))
      if (typeMissing.length > 0) result.typeMissing.push([key, `${type}: ${typeMissing.slice(0, 6).join(', ')}`])
      const foreign = [...allTypeFields].filter((field) => !listed.has(field) && present(answers, field))
      if (foreign.length > 0) result.foreign.push([key, `${type}: ${foreign.slice(0, 6).join(', ')}${foreign.length > 6 ? ` +${foreign.length - 6}` : ''}`])
      // M10: a level that is not the default carries a citation.
      const uncited: string[] = []
      for (const part of PARTS) {
        const holder = answers?.[part] ?? {}
        for (const [field, value] of Object.entries(holder)) {
          if (field.endsWith('_source') || field.endsWith('_fact') || typeof value !== 'string') continue
          const needs = (citeLevels.get(field)?.has(value) && !NOT_FOUND.has(value)) || (medalLevels.get(type)?.get(field)?.has(value) && !NOT_FOUND.has(value) && (!listed.has(field) || asked.has(field)))
          const reviewed = part === 'qualityOfLife' && hasSource(answers?.qualityOfLife?.review_numbers_source)
          if (needs && !hasSource(sourceOf(answers, part, field)) && !reviewed && !(field === 'organisation_type' && sourceOf(answers, part, field) === 0)) uncited.push(`${part}.${field}=${value}`)
        }
      }
      if (uncited.length > 0) result.uncited.push([key, `${uncited.slice(0, 5).join(', ')}${uncited.length > 5 ? ` +${uncited.length - 5}` : ''}`])
      // M9: every cited marker resolves to a source; every passage of the drawer is cited by its own answer.
      const known = new Set(sources.map((s) => s.n))
      const cited = new Set<number>()
      const badMarkers: string[] = []
      for (const part of PARTS) for (const [field, value] of Object.entries(answers?.[part] ?? {})) {
        if (!field.endsWith('_source') && field !== 'review_numbers_source') continue
        for (const n of sourceNumbers(value)) {
          cited.add(n)
          if (n !== 0 && !known.has(n)) badMarkers.push(`${part}.${field}->${n}`)
        }
      }
      for (const text of summaries) for (const n of summaryMarkers(text)) {
        cited.add(n)
        if (!known.has(n)) badMarkers.push(`summary [${n}]`)
      }
      if (badMarkers.length > 0) result.unresolved.push([key, `${badMarkers.slice(0, 5).join(', ')}${badMarkers.length > 5 ? ` +${badMarkers.length - 5}` : ''}`])
      const orphans: string[] = []
      for (const [where, byN] of Object.entries(passages ?? {})) {
        if (where.includes(':')) continue   // a list item's passage: its own item cites it
        const [part, field] = where.split('.')
        const own = new Set(sourceNumbers(sourceOf(answers, part, field ?? '')))
        // A rating's passage is cited by the review page's numbers, as a sub-rating's by the sub-ratings' source.
        if (part === 'qualityOfLife') for (const n of [...sourceNumbers(answers?.qualityOfLife?.review_numbers_source), ...sourceNumbers(answers?.qualityOfLife?.sub_ratings_source)]) own.add(n)
        for (const n of Object.keys(byN)) if (!own.has(Number(n))) orphans.push(`${where}[${n}]`)
      }
      if (orphans.length > 0) result.orphanPassages.push([key, `${orphans.slice(0, 5).join(', ')}${orphans.length > 5 ? ` +${orphans.length - 5}` : ''}`])
      result.researchItems += sources.length
      result.researchUncited += sources.filter((s) => !cited.has(s.n)).length
    },
  }
}

export function answerChecks(scan: AnswerScan, employers: number): BatchResult[] {
  const rate = (f: Failing) => `${f.length} of ${employers} employers`
  return [
    verdict('M4 all medal questions answered', scan.unanswered, `all ${employers} evidence-scored employers answer every medal question they are asked.`,
      `${rate(scan.unanswered)} miss an answer to a medal question their type asks.`,
      'backfill from the answer\'s own evidence (python/experiments/version_align_2026_10_24: census.py --check, bf.py) or re-record (python/experiments/tools/score_queue.py add KEY); nothing found is written explicitly'),
    verdict('M5 own type questions only', [...scan.typeMissing.map(([k, d]) => [k, `missing ${d}`] as [string, string]), ...scan.foreign.map(([k, d]) => [k, `holds another type's ${d}`] as [string, string])],
      `every employer holds its type's questions and none of another type's.`,
      `${scan.typeMissing.length} employers miss a question their type asks, ${scan.foreign.length} hold another type's question (a re-typed answer keeps its old fields).`,
      'drop the other type\'s fields with a re-record of the answer under its type (hand_score.py update KEY) and backfill missing type questions (census.py --check); never leave a field the type is not asked'),
    verdict('M9 no orphan citations', [...scan.unresolved.map(([k, d]) => [k, `unresolved ${d}`] as [string, string]), ...scan.orphanPassages.map(([k, d]) => [k, `orphan passage ${d}`] as [string, string])],
      `every cited marker resolves to a source and every drawer passage is cited by its answer (${scan.researchUncited} of ${scan.researchItems} research items are uncited by design).`,
      `${scan.unresolved.length} employers cite a marker with no source, ${scan.orphanPassages.length} have a drawer passage its answer does not cite.`,
      'fix the answer\'s *_source or summary [n] (python3 python/accuracy_guard.py report lists the same for batch 1) or drop the passage by re-scoring the answer',
      [`research items not cited by any answer or summary: ${scan.researchUncited} of ${scan.researchItems} (allowed: the numbered evidence is everything the search returned; the drawer shows only what an answer rests on)`]),
    verdict('M10 medals carry a citation', scan.uncited, `every non-default level carries a citation.`,
      `${rate(scan.uncited)} hold a non-default level with no citation.`,
      'cite the item (hand_score.py update KEY with the @item) or set the level to nothing found: the owner, 2026-10-10, "cite all evidence"'),
  ]
}

/** M11, the part that needs the stored scores: the score columns shown on the employer vs the scorecard's, and the score ranges. */
export function numbersLineUpData(failing: Failing, employers: number): BatchResult {
  return verdict('M11 numbers line up (scores)', failing, `${employers} employers: the shown scores equal the stored scorecard's, all in 0-100.`,
    `${failing.length} of ${employers} employers show a score that differs from its scorecard's, or a score outside 0-100.`,
    'python3 python/ai_batch.py reapply --keys KEY,... or the start re-score (apply --watch) rewrites the employer record from the scorecard',
    ['compared: ai_score / ai_impact_score / employee_qol_score columns vs round(scores.audit / impact / qualityOfLife); scores in 0-100; overall finite',
      'covered by batch 1 (AccuracyGuardrails): staff count vs size level, helped vs Reach, philanthropy / climate / nature figures vs band; by DevGuardrails 7: combined vibe + size score'])
}

export function configMedalChecks(config: ScorecardConfig = loadScorecardConfig(), typeQuestions: TypeQuestions | null = getTypeQuestions()): BatchResult[] {
  const ladders = medalLadders(config, typeQuestions)
  const classify = ladderClassifier(config)
  return [oneBaselineCheck(ladders, classify), medalOrderCheck(ladders), uniqueWeightsCheck(ladders), worthSomethingCheck(ladders), accusatoryCheck(ladders),
    longDescriptionsCheck(ladders), numbersLineUpCheck(config), ladderLengthCheck(ladders, classify)]
}

export type { StoredAnswer }
