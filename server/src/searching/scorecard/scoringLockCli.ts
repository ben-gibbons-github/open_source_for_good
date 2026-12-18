import { writeFileSync } from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath } from 'node:url'
import { loadScorecardConfig, readsAnswers, referenceAnswers, SCORE_NAMES, scoreScorecard, scorecardMatrix, type ScorecardAnswers, type ScorecardConfig } from './CompanyScorecard.js'

// Writes scoring_lock.json: the scores the scorecard gives today, for ScoringLock.test.ts to hold every later change
// to (a change to how scores are shown must not move a score). The cases: every stored employer scorecard's answers
// (as the server re-scores them at startup), and answers made from the ordinary employer (referenceAnswers) with one
// thing changed: each answer to each question, each review number, each list item and tag, each red flag's and floor's
// condition, at each organisation size; and the worst, best and nothing-known employers. Rebuild it only when scores
// are meant to change: `npm run scorecard:lock`.

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const OUT = path.join(moduleDir, 'scoring_lock.json')
const DB = process.env.SCORECARD_LOCK_DB ?? path.join(moduleDir, '..', '..', '..', 'cache', 'scraped_jobs.sqlite')

// What the scoring reads beyond the answers (scorecard v6, and the seriousness meter): the marks the gate stores.
const MARKS: Partial<Record<string, string[]>> = { audit: ['allegation_gravity', 'registered_nonprofit'], impact: ['agency'], qualityOfLife: ['review_counts'] }

/**
 * Only what scoring reads: question answers, review numbers, list items, tags and the gate's marks (no summaries). With
 * review weights (scorecard v6), a quality-of-life answer's source too: its weight is its source's review count.
 */
function scoringInputs(config: ScorecardConfig, answers: ScorecardAnswers): ScorecardAnswers {
  const out: ScorecardAnswers = {}
  const suffix = config.sourceSuffix
  for (const score of SCORE_NAMES) {
    const part = answers?.[score] ?? {}
    const kept: Record<string, unknown> = {}
    const weighed = Boolean(config.reviewEvidence) && score === 'qualityOfLife'
    for (const question of config.questions[score]) {
      if (part[question.key] !== undefined) kept[question.key] = part[question.key]
      if (weighed && part[`${question.key}${suffix}`] !== undefined && part[`${question.key}${suffix}`] !== null) kept[`${question.key}${suffix}`] = part[`${question.key}${suffix}`]
    }
    for (const { key } of config.numbers[score] ?? []) {
      if (part[key] !== undefined) kept[key] = part[key]
    }
    const numbersSource = `${config.numberSource[score]}${suffix}`
    if (weighed && config.numberSource[score] && part[numbersSource] !== undefined && part[numbersSource] !== null) kept[numbersSource] = part[numbersSource]
    // 9.92.0: the category ratings' own review page, when they come from another page than the overall rating.
    if (weighed && part.sub_ratings_source !== undefined && part.sub_ratings_source !== null) kept.sub_ratings_source = part.sub_ratings_source
    for (const { key } of config.lists[score] ?? []) {
      kept[key] = (Array.isArray(part[key]) ? part[key] : []).map((item: any) => (weighed && typeof item?.source === 'number' ? { item: item?.item, source: item.source } : { item: item?.item }))
    }
    for (const mark of MARKS[score] ?? []) {
      if (part[mark] !== undefined && part[mark] !== null) kept[mark] = part[mark]
    }
    out[score] = kept
  }
  // 9.18.0: what the layer reads beyond the scorecard's own questions (the levels read by hand, the venture round, the
  // posted-pay share: ScoreLayer.ts).
  for (const row of Object.values(config.layer?.scores ?? {}).flatMap((part) => part.rows)) {
    if (row.part && row.field && answers?.[row.part]?.[row.field] !== undefined) out[row.part][row.field] = answers[row.part][row.field]
  }
  out.tags = (Array.isArray(answers?.tags) ? answers.tags : []).map((tag: any) => ({ tag: tag?.tag }))
  return out
}

type Change = [owner: string, key: string, value: unknown]

function withChanges(base: ScorecardAnswers, changes: Change[]): ScorecardAnswers {
  const out: ScorecardAnswers = JSON.parse(JSON.stringify(base))
  for (const [owner, key, value] of changes) {
    if (owner === 'tags') out.tags = value
    else out[owner] = { ...(out[owner] ?? {}), [key]: value }
  }
  return out
}

/**
 * What an employer's answers change from the ordinary employer's (a missing answer as null). 9.75.1: a stored null the
 * ordinary employer doesn't hold is a change too, replayed as stored ("Choa: its changes don't replay its answers": its
 * future_impact was null). Since 9.76.1 the layer reads a null as not answered, like an absent answer (layerAnswersOf).
 */
function changesFrom(base: ScorecardAnswers, answers: ScorecardAnswers): Change[] {
  const changes: Change[] = []
  for (const score of SCORE_NAMES) {
    const keys = new Set([...Object.keys(base[score] ?? {}), ...Object.keys(answers[score] ?? {})])
    for (const key of keys) {
      const value = answers[score]?.[key] ?? null
      const storedNull = answers[score]?.[key] === null && base[score]?.[key] === undefined
      if (storedNull || JSON.stringify(value) !== JSON.stringify(base[score]?.[key] ?? null)) changes.push([score, key, value])
    }
  }
  if (JSON.stringify(answers.tags ?? []) !== JSON.stringify(base.tags ?? [])) changes.push(['tags', 'tags', answers.tags ?? []])
  return changes
}

function generatedCases(config: ScorecardConfig, reference: ScorecardAnswers): Array<{ name: string; changes: Change[] }> {
  const sizeQuestion = config.sizeTemper?.question ?? 'organisation_size'
  const sizes = [null, ...Object.keys(config.sizeTemper?.t ?? {})]
  const atSize = (size: string | null): Change[] => (size ? [['audit', sizeQuestion, size]] : [])
  const cases: Array<{ name: string; changes: Change[] }> = [{ name: 'ordinary employer', changes: [] }]
  const worst: Change[] = []
  const best: Change[] = []
  const unknown: Change[] = []
  for (const score of SCORE_NAMES) {
    for (const question of config.questions[score]) {
      const values = [...question.levels.map((level) => level.name), ...(question.unknown ? [config.unknown] : []), null]
      for (const size of score === 'audit' ? sizes : [null]) {
        for (const value of values) {
          cases.push({ name: `${score}.${question.key}=${value}${size ? ` at ${size}` : ''}`, changes: [...atSize(size), [score, question.key, value]] })
        }
      }
      const known = question.levels.filter((level) => typeof level.goodness === 'number')
      if (question.kind === 'ordinal' && known.length > 0 && question.key !== sizeQuestion) {
        const sorted = [...known].sort((a, b) => a.goodness! - b.goodness!)
        worst.push([score, question.key, sorted[0].name])
        best.push([score, question.key, sorted[sorted.length - 1].name])
      }
      if (question.unknown) unknown.push([score, question.key, config.unknown])
    }
    for (const { key, scale } of config.numbers[score] ?? []) {
      const samples = scale === 5 ? [1, 2, 2.5, 3, 3.5, 4, 4.5, 5] : [0, 10, 25, 50, 75, 90, 100]
      for (const value of [...samples, null]) cases.push({ name: `${score}.${key}=${value}`, changes: [[score, key, value]] })
      unknown.push([score, key, null])
    }
    for (const { key, items, sign } of config.lists[score] ?? []) {
      for (const item of items) cases.push({ name: `${score}.${key} found ${item}`, changes: [[score, key, [{ item }]]] })
      cases.push({ name: `${score}.${key} all found`, changes: [[score, key, items.map((item) => ({ item }))]] })
      ;(sign < 0 ? worst : best).push([score, key, items.map((item) => ({ item }))])
    }
  }
  for (const tag of config.tags) cases.push({ name: `tag ${tag}`, changes: [['tags', 'tags', [{ tag }]]] })
  best.push(['tags', 'tags', config.tags.map((tag) => ({ tag }))])
  config.penalties.forEach((penalty, i) => {
    const changes: Change[] = Object.entries(penalty.when).map(([key, wanted]) => {
      const owner = SCORE_NAMES.find((score) => config.questions[score].some((q) => q.key === key) || (config.numbers[score] ?? []).some((n) => n.key === key)
        || (config.lists[score] ?? []).some((l) => l.key === key))!
      const isList = (config.lists[owner] ?? []).some((l) => l.key === key)
      return [owner, key, isList ? [{ item: wanted[0] }] : wanted[0]]
    })
    for (const size of sizes) cases.push({ name: `red flag ${i} (${penalty.label})${size ? ` at ${size}` : ''}`, changes: [...atSize(size), ...changes] })
  })
  config.floors.forEach((floor, i) => {
    cases.push({ name: `floor ${i}`, changes: Object.entries(floor.when).map(([key, wanted]) => ['impact', key, wanted[0]] as Change) })
  })
  for (const size of sizes) {
    cases.push({ name: `worst employer${size ? ` at ${size}` : ''}`, changes: [...worst, ...atSize(size)] })
    cases.push({ name: `best employer${size ? ` at ${size}` : ''}`, changes: [...best, ...atSize(size)] })
  }
  cases.push({ name: 'nothing known', changes: unknown })
  // Scorecard v6: review answers weighed by the reviews behind them; a staffing agency's or job board's mission; a
  // registered nonprofit agency keeping its own.
  if (config.reviewEvidence) {
    const numbers = `${config.numberSource.qualityOfLife}${config.sourceSuffix}`
    for (const reviews of [5, 20, 100, 1000]) {
      cases.push({ name: `review rating 4.8 from ${reviews} reviews`, changes: [['qualityOfLife', 'review_rating', 4.8], ['qualityOfLife', numbers, 1],
        ['qualityOfLife', 'review_counts', { 1: reviews }]] })
      cases.push({ name: `harassment theme from ${reviews} reviews`, changes: [['qualityOfLife', 'complaint_themes', [{ item: 'harassment_or_discrimination', source: 2 }]],
        ['qualityOfLife', 'review_counts', { 2: reviews }]] })
      cases.push({ name: `hostile culture from ${reviews} reviews`, changes: [['qualityOfLife', 'culture', 'toxic'], ['qualityOfLife', `culture${config.sourceSuffix}`, 3],
        ['qualityOfLife', 'review_counts', { 3: reviews }]] })
    }
  }
  if (config.agency) {
    const mission: Change[] = [['impact', 'impact_area', 'health_and_medical'], ['impact', 'mission_centrality', 'core_mission'], ['impact', 'depth_of_need', 'high']]
    cases.push({ name: 'a mission claim', changes: mission })
    cases.push({ name: 'an agency with a mission claim', changes: [...mission, ['impact', 'agency', true]] })
    cases.push({ name: 'a registered nonprofit agency', changes: [...mission, ['impact', 'agency', true], ['audit', 'registered_nonprofit', 4]] })
  }
  return cases
}

function main(): void {
  const config = loadScorecardConfig()
  const reference = referenceAnswers(config)
  if (!reference) throw new Error('The scorecard has no ordinary employer (reference answers)')
  const lockedReference = scoringInputs(config, reference)
  const expected = (answers: ScorecardAnswers) => {
    const s = scoreScorecard(config, answers)
    return { audit: s.audit, impact: s.impact, qualityOfLife: s.qualityOfLife, auditLimited: s.auditLimited,
      qualityOfLifeLimited: s.qualityOfLifeLimited, penalties: s.penalties, auditPenaltyShare: s.auditPenaltyShare }
  }
  const db = new DatabaseSync(DB, { readOnly: true })
  const rows = db.prepare("SELECT name, scorecard_json FROM scraped_employer_cache WHERE scorecard_json != '' ORDER BY employer_key").all() as Array<{ name: string; scorecard_json: string }>
  const employers = rows.flatMap((row) => {
    const stored = JSON.parse(row.scorecard_json)
    if (!readsAnswers(config, stored.scorecardVersion)) return []
    const answers = scoringInputs(config, stored.answers)
    const changes = changesFrom(lockedReference, answers)
    // Locked as the test will replay it: the ordinary employer with these changes.
    return [{ name: row.name, changes, expected: expected(withChanges(lockedReference, changes)) }]
  })
  const unreplayed: string[] = []
  for (const employer of employers) {
    const stored = rows.find((row) => row.name === employer.name)!
    const direct = expected(scoringInputs(config, JSON.parse(stored.scorecard_json).answers))
    if (JSON.stringify(direct) !== JSON.stringify(employer.expected)) unreplayed.push(employer.name)
  }
  if (unreplayed.length) throw new Error(`${unreplayed.length} employers' changes don't replay their answers: ${unreplayed.slice(0, 20).join(', ')}`)
  const generated = generatedCases(config, lockedReference).map(({ name, changes }) => ({ name, changes, expected: expected(withChanges(lockedReference, changes)) }))
  // The points the scorecard tray shows for each answer, for the ordinary employer: how the breakdown is shown may move
  // a question's points by a constant (where its zero is), never one answer's against another's.
  const matrix = scorecardMatrix(config, lockedReference)
  const optionPoints = Object.fromEntries(SCORE_NAMES.map((score) => [score, Object.fromEntries(matrix[score].rows.map((row) =>
    [row.key, Object.fromEntries(row.options.map((option) => [option.value, option.points]))]))]))
  const lock = { scorecardVersion: config.scorecardVersion, builtAt: new Date().toISOString().slice(0, 10), reference: lockedReference, optionPoints, employers, generated }
  writeFileSync(OUT, JSON.stringify(lock) + '\n')
  console.log(`Wrote ${OUT}: ${employers.length} stored employers and ${generated.length} generated cases.`)
}

main()
