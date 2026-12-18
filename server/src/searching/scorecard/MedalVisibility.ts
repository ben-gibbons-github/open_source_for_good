/**
 * Every medal shown (2026-10-25, the owner: "we show all the medals. None are hidden from the user or from any agents.").
 *
 * What the user's medal view must list for an employer of a type: every medal question of each score (the scorecard's
 * medal questions, shared ones included), and for the Impact tab every type question the type is asked, whose condition
 * holds (type_questions.json, askedWhen, the layer's `when` rows) and that the layer labels, plus `care_owners` for a care
 * or education provider. Every level of a medal question is listed (the Baseline included, at its default), except the
 * levels a scorecard `hiddenLevels` rule names: `KNOWN_HIDDEN_LEVELS` pins those, so any new hiding fails the tests and the
 * dev start until the owner decides it (guardrails.md, batch 4).
 *
 * The agents' lists (python/medal_visibility.py writes them to server/cache/medal_visibility.json) are checked by
 * MedalViewGuardrails.ts against the same expectation.
 */
import { REMOVED_FROM_TRAY, SCORE_NAMES, scorecardMatrix, type ScorecardConfig, type ScorecardAnswers, type ScorecardMatrixRow, type ScoreName } from './CompanyScorecard.js'
import { getTypeQuestions, type AskedWhen, type LayerRow, type TypeQuestions } from './ScoreLayer.js'

/** The layer's question that carries the care or education provider's owners (CompanyScorecard.ts CARE_KEY). */
export const CARE_OWNERS_KEY = 'care_owners'

/**
 * The levels a scorecard `hiddenLevels` rule hides from the tray, as the code stands on 2026-10-25. Each is a decision for the
 * owner (guardrails.md, batch 4, "Hidden medals"): it is listed here so that nothing is hidden without being written down.
 * environment: severe is a finding's worst level, whose points are the same as `major`'s (scorecard.json).
 */
export const KNOWN_HIDDEN_LEVELS: Readonly<Record<string, readonly string[]>> = { environment: ['severe'] }

/**
 * The agents' known gaps (python/medal_visibility.py KNOWN_AGENT_GAPS, mirrored here). None since 2026-10-25: accessibility is
 * removed from the tray (CompanyScorecard.REMOVED_FROM_TRAY), so it is no medal any agent must be shown.
 */
export const KNOWN_AGENT_GAPS: readonly string[] = []

/** A type no employer is given (the owner, 2026-10-22: never `other`): no agent is shown its questions (python/medal_visibility.py). */
export const NEVER_TYPED = ['other'] as const

/** Answers under which every conditional type question is asked (a sample): the Impact product's business use, a small firm. */
export function sampleAnswersAll(type: string): ScorecardAnswers {
  return { audit: { organisation_size: 'small_10_to_99' }, impact: { organisation_type: type, product_purpose: 'business_product' } }
}

/** Answers under which only the unconditional type questions are asked. */
export function sampleAnswersBare(type: string): ScorecardAnswers {
  return { impact: { organisation_type: type } }
}

/** The medal questions of a score, as its tray lists them: its own and the shared ones (CompanyScorecard.questionsFor). */
export function medalKeysOf(config: ScorecardConfig, score: ScoreName): string[] {
  const own = config.questions[score]
  const shared = (config.shared[score] ?? []).map(({ owner, key }) => config.questions[owner].find((q) => q.key === key)).filter((q): q is NonNullable<typeof q> => Boolean(q))
  return [...own, ...shared].filter((q) => q.kind === 'medal' && !REMOVED_FROM_TRAY.includes(q.key)).map((q) => q.key)
}

function givenValue(answers: ScorecardAnswers, part: string, field: string): unknown {
  const holder = answers?.[part]
  return holder && typeof holder === 'object' && Object.prototype.hasOwnProperty.call(holder, field) ? holder[field] : undefined
}

function holds(answers: ScorecardAnswers, when: AskedWhen): boolean {
  const value = givenValue(answers, when.part, when.field)
  const text = value === undefined || value === null ? when.missing ?? 'missing' : String(value)
  return when.levels.includes(text)
}

/** The layer's conditions per question: type_questions.json's askedWhen and the layer rows' `when` (as DevGuardrails reads them). */
function conditionsOf(config: ScorecardConfig, typeQuestions: TypeQuestions | null): Map<string, AskedWhen[]> {
  const out = new Map<string, AskedWhen[]>()
  for (const [field, when] of Object.entries(typeQuestions?.askedWhen ?? {})) out.set(field, [when])
  for (const score of SCORE_NAMES) {
    for (const row of (config.layer?.scores[score]?.rows ?? []) as LayerRow[]) {
      if (!row.field || !row.when) continue
      const list = out.get(row.field) ?? []
      list.push({ part: row.when.part, field: row.when.field, levels: row.when.levels, missing: row.when.missing })
      out.set(row.field, list)
    }
  }
  return out
}

/** The type questions an employer of `type` with these answers is asked (the type's list, a conditional one only when it holds). */
export function askedTypeQuestions(type: string, answers: ScorecardAnswers, typeQuestions: TypeQuestions | null, config: ScorecardConfig): string[] {
  const conditions = conditionsOf(config, typeQuestions)
  return (typeQuestions?.types[type]?.questions ?? []).filter((field) => {
    const when = conditions.get(field)
    return !when || when.some((w) => holds(answers, w))
  })
}

/** The layer's questions that can earn points (a row with positive points): the type questions that can earn a medal. */
export function positiveFields(config: ScorecardConfig): Set<string> {
  const out = new Set<string>()
  for (const score of SCORE_NAMES) {
    for (const row of (config.layer?.scores[score]?.rows ?? []) as LayerRow[]) {
      if (row.field && row.points > 0) out.add(row.field)
    }
  }
  return out
}

/** Whether the type's care or education rows are the ones its layer names. */
export function isCareType(config: ScorecardConfig, type: string): boolean {
  return (config.layer?.overall.careTypes ?? []).includes(type)
}

/**
 * What the tray must list for each score, for an employer of this type with these answers: the medal questions of the score,
 * and (Impact) the asked type questions the layer labels, plus `care_owners` for a care or education provider.
 */
export function expectedTrayKeys(config: ScorecardConfig, type: string, answers: ScorecardAnswers, typeQuestions: TypeQuestions | null = getTypeQuestions()): Record<ScoreName, string[]> {
  const positive = positiveFields(config)
  const asked = askedTypeQuestions(type, answers, typeQuestions, config).filter((field) => positive.has(field))
  const care = isCareType(config, type) ? [CARE_OWNERS_KEY] : []
  return {
    audit: medalKeysOf(config, 'audit'),
    qualityOfLife: medalKeysOf(config, 'qualityOfLife'),
    impact: [...medalKeysOf(config, 'impact'), ...asked, ...care],
  }
}

/** The rows a tray lists, by score (the same payload the user's medal view gets). */
export function trayRowsFor(config: ScorecardConfig, answers: ScorecardAnswers): Record<ScoreName, ScorecardMatrixRow[]> {
  const matrix = scorecardMatrix(config, answers)
  return { audit: matrix.audit.rows, qualityOfLife: matrix.qualityOfLife.rows, impact: matrix.impact.rows }
}

/** What a type's tray lacks, from one build of its tray: the expected keys it does not list, and the levels missing from its medal rows. */
export function trayGaps(config: ScorecardConfig, type: string, answers: ScorecardAnswers, typeQuestions: TypeQuestions | null = getTypeQuestions()): { missing: string[]; levels: string[] } {
  const expected = expectedTrayKeys(config, type, answers, typeQuestions)
  const shown = trayRowsFor(config, answers)
  const missing: string[] = []
  const levels: string[] = []
  for (const score of SCORE_NAMES) {
    const byKey = new Map(shown[score].map((row) => [row.key, row]))
    for (const key of expected[score]) if (!byKey.has(key)) missing.push(`${score}: ${key}`)
    for (const key of medalKeysOf(config, score)) {
      const row = byKey.get(key)
      const question = questionOf(config, score, key)
      if (!row || !question) continue
      const hidden = config.medals?.hiddenLevels?.[key] ?? []
      const listed = new Set(row.options.map((option) => option.value))
      for (const level of question.levels) {
        if (!hidden.includes(level.name) && !listed.has(level.name)) levels.push(`${score}: ${key} lacks level ${level.name} (${type})`)
      }
    }
  }
  return { missing, levels }
}

/** Expected keys the tray does not list, by score ("impact: essential_needs"). */
export function missingFromTray(config: ScorecardConfig, type: string, answers: ScorecardAnswers, typeQuestions: TypeQuestions | null = getTypeQuestions()): string[] {
  return trayGaps(config, type, answers, typeQuestions).missing
}

/** The medal rows of a tray that list fewer levels than their question has (not counting a hidden one). */
export function levelsMissing(config: ScorecardConfig, type: string, answers: ScorecardAnswers, typeQuestions: TypeQuestions | null = getTypeQuestions()): string[] {
  return trayGaps(config, type, answers, typeQuestions).levels
}

/** The question a score's tray lists under this key (its own or a shared one). */
function questionOf(config: ScorecardConfig, score: ScoreName, key: string) {
  const own = config.questions[score]
  const shared = (config.shared[score] ?? []).map(({ owner, key: k }) => config.questions[owner].find((q) => q.key === k))
  return [...own, ...shared].find((q) => q?.key === key)
}

/**
 * What an agent must be shown for a type (python/medal_visibility.py writes what each agent's list shows): every medal question
 * of any score (the Impact ones, the audit and quality-of-life ones), the type's own listed questions, and `care_owners` for a
 * care or education provider; the known agent gaps are left out (KNOWN_AGENT_GAPS).
 */
export function expectedAgentKeys(config: ScorecardConfig, type: string, typeQuestions: TypeQuestions | null = getTypeQuestions()): string[] {
  const medals = SCORE_NAMES.flatMap((score) => medalKeysOf(config, score))
  const listed = typeQuestions?.types[type]?.questions ?? []
  const care = isCareType(config, type) ? [CARE_OWNERS_KEY] : []
  const gaps = new Set<string>(KNOWN_AGENT_GAPS)
  return [...new Set([...medals, ...listed, ...care])].filter((key) => !gaps.has(key)).sort()
}

/** The levels the config hides from the tray (hiddenLevels) that differ from the pinned known ones. */
export function unpinnedHiddenLevels(config: ScorecardConfig): string[] {
  const hidden = config.medals?.hiddenLevels ?? {}
  const out: string[] = []
  for (const [key, levels] of Object.entries(hidden)) {
    for (const level of levels) if (!(KNOWN_HIDDEN_LEVELS[key] ?? []).includes(level)) out.push(`${key}=${level}`)
  }
  for (const key of Object.keys(KNOWN_HIDDEN_LEVELS)) {
    for (const level of KNOWN_HIDDEN_LEVELS[key]) if (!(hidden[key] ?? []).includes(level)) out.push(`${key}=${level} (pinned but no longer hidden: update KNOWN_HIDDEN_LEVELS)`)
  }
  return out
}

/** Every type the configuration lists (type_questions.json), with its name. */
export function listedTypes(typeQuestions: TypeQuestions | null = getTypeQuestions()): string[] {
  return Object.keys(typeQuestions?.types ?? {}).sort()
}
