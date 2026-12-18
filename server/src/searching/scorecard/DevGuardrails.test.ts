// The owner's guardrails of 2026-10-25 (DevGuardrails.ts, guardrails.md). Every test uses its own in-memory database and its
// own temp directory for the two exports: server tests once wrote the live database.
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))
// The re-balance asserts read the live weight files' records, which these tests do not write: RebalanceGuardrails.test.ts covers them
// on temp directories.
vi.mock('./RebalanceGuardrails.js', () => ({
  rebalanceChecks: () => ['R1 medal re-balance', 'R2 user-facing re-balance', 'R3 one user-facing score'].map((name) => ({ name, ok: true, summary: 'not checked here', lines: [] })),
}))

const guardrails = await import('./DevGuardrails.js')
type GuardrailCheck = import('./DevGuardrails.js').GuardrailCheck
const { loadScorecardConfig } = await import('./CompanyScorecard.js')
const { getTypeQuestions } = await import('./ScoreLayer.js')
const { setCurrentVersionsForTesting } = await import('./ScoringVersions.js')
const { setHandAnswersForTesting } = await import('./HandAnswers.js')

const config = loadScorecardConfig()
const typeQuestions = getTypeQuestions()!
const NOW = { version: '9.121.0', weightsVersion: '1.0.0' }
let dir: string
let readerGrades: string
let rankOrder: string

function freshDb(): DatabaseSync {
  const db = new DatabaseSync(':memory:')
  db.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '',
             scorecard_prompt_version TEXT NOT NULL DEFAULT '', scorecard_pipeline_version TEXT NOT NULL DEFAULT '', scorecard_weights_version TEXT NOT NULL DEFAULT '');
           CREATE TABLE ai_batch_items (local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, answer TEXT, applied_at_ms INTEGER, apply_error TEXT,
             pipeline_version TEXT, PRIMARY KEY (local_id, task, key));
           CREATE TABLE ai_batch_jobs (local_id TEXT PRIMARY KEY, model TEXT);
           CREATE TABLE ai_batch_review (local_id TEXT, task TEXT, key TEXT, status TEXT);`)
  return db
}

/** A complete answer of a type: the type's own questions at their first level, the every-employer questions, a clean record. */
function answersOf(type: string, extra: Record<string, Record<string, unknown>> = {}, writer: 'worker' | 'session' | 'model' = 'worker'): Record<string, any> {
  const own = typeQuestions.types[type]?.questions ?? []
  const levels = (field: string) => Object.keys(config.layer?.labels?.questions[field]?.names ?? {})
  const by = writer === 'model' ? {} : writer === 'worker' ? { answered_by: 'hand', scored_by: 'worker' } : { answered_by: 'hand' }
  return {
    audit: { ...by, organisation_size: 'medium_100_to_999', ownership_structure: 'nonprofit_or_charity', legal_severity: 'none_found', ...(extra.audit ?? {}) },
    qualityOfLife: { overall_sentiment: 'positive', ...(extra.qualityOfLife ?? {}) },
    impact: { organisation_type: type, job_kind: 'hourly_frontline', labour_relations: 'none_shown', depth_of_need: 'serious_need', entity_kind: 'independent',
      essential_needs: 'bronze', chips: ['social_safety_housing_community', 'none', 'none'], ...Object.fromEntries(own.map((field) => [field, levels(field)[0] ?? 'none'])), ...(extra.impact ?? {}) },
  }
}

function addEmployer(key: string, answers: Record<string, any>, savedAtMs = 1_000_000, weights = '1.0.0'): void {
  const card = { promptVersion: '8.0', scorecardVersion: 'v11', answers, scores: { audit: 60, impact: 70, qualityOfLife: 60 }, sources: [], dropped: 0, savedAtMs }
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, name, scorecard_json, scorecard_pipeline_version, scorecard_weights_version) VALUES (?, ?, ?, ?, ?)')
    .run(key, key, JSON.stringify(card), '9.121.0', weights)
}

function addItem(key: string, localId: string, model: string, appliedAtMs = 1_000_500): void {
  memory.prepare(`INSERT INTO ai_batch_items (local_id, task, key, answer, applied_at_ms) VALUES (?, 'company-ai', ?, '{}', ?)`).run(localId, key, appliedAtMs)
  memory.prepare('INSERT OR IGNORE INTO ai_batch_jobs (local_id, model) VALUES (?, ?)').run(localId, model)
}

function writeReaderGrades(keys: string[], overalls: number[], options: { excluded?: Record<string, string>; version?: number } = {}): void {
  const grades = Object.fromEntries(keys.map((k, i) => [k, { overall: overalls[i], impact: 60, org: 60, qol: 60, readings: 2 }]))
  writeFileSync(readerGrades, JSON.stringify({ version: options.version ?? 2, exportedAt: '2026-10-25T10:00:00+0000', scoredAtExport: keys.length,
    excluded: options.excluded ?? {}, keys, grades }))
}

function writeRankOrder(prefix: Array<[string, number, number, number]>, options: { beyond?: Record<string, [number, number, number, number]>; queueStatus?: Record<string, string>; formula?: { version?: string; hash?: string } } = {}): void {
  writeFileSync(rankOrder, JSON.stringify({ version: 1, exportedAt: '2026-10-25T10:00:00+0000', total: 600_000, window: prefix.length,
    formula: { version: guardrails.COMBINED_FORMULA_VERSION, hash: guardrails.combinedFormulaHash(), ...(options.formula ?? {}) },
    prefix, beyond: options.beyond ?? {}, queueStatus: options.queueStatus ?? {} }))
}

const stored = () => guardrails.storedAnswers(memory as never, config)
const byName = (checks: GuardrailCheck[], name: string) => checks.find((c) => c.name === name)!

beforeEach(() => {
  memory = freshDb()
  dir = mkdtempSync(path.join(tmpdir(), 'guardrails-'))
  readerGrades = path.join(dir, 'dev_reader_grades.json')
  rankOrder = path.join(dir, 'dev_rank_order.json')
  guardrails.setGuardrailFilesForTesting({ readerGrades, rankOrder })
  setCurrentVersionsForTesting(NOW)
  setHandAnswersForTesting({}, {})
})
afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  guardrails.setGuardrailFilesForTesting(undefined)
  setCurrentVersionsForTesting(undefined)
  setHandAnswersForTesting(null)
})

describe('1 and 5: a reader grade for every scored employer, listed highest first', () => {
  it('passes when every stored scorecard has a grade and the order is sorted', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    addEmployer('globex', answersOf('school_or_district'))
    writeReaderGrades(['globex', 'acme'], [71.5, 60])
    const [coverage, sorted] = guardrails.readerGradesChecks(stored(), readerGrades)
    expect(coverage.ok).toBe(true)
    expect(coverage.summary).toMatch(/every employer with a stored scorecard/)
    expect(sorted.ok).toBe(true)
  })

  it('fails on a scored employer without a grade, naming it, and passes a deliberately excluded one', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    addEmployer('anthropic', answersOf('software_or_internet'))
    addEmployer('initech', answersOf('software_or_internet'))
    writeReaderGrades(['acme'], [60], { excluded: { anthropic: 'conflict of interest' } })
    const [coverage] = guardrails.readerGradesChecks(stored(), readerGrades)
    expect(coverage.ok).toBe(false)
    expect(coverage.summary).toMatch(/1 without a reader grade/)
    expect(coverage.lines.join('\n')).toMatch(/examples: initech/)
    expect(coverage.fix).toMatch(/export-dev/)
  })

  it('fails when the export is missing, old, or not sorted highest first', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    let checks = guardrails.readerGradesChecks(stored(), readerGrades)
    expect(checks.every((c) => !c.ok)).toBe(true)
    expect(checks[0].summary).toMatch(/missing/)
    writeReaderGrades(['acme'], [60], { version: 1 })
    checks = guardrails.readerGradesChecks(stored(), readerGrades)
    expect(checks[0].summary).toMatch(/old format/)
    addEmployer('globex', answersOf('school_or_district'))
    writeReaderGrades(['acme', 'globex'], [60, 71.5])
    checks = guardrails.readerGradesChecks(stored(), readerGrades)
    expect(byName(checks, 'reader grades').ok).toBe(true)
    expect(byName(checks, 'sorted grades').ok).toBe(false)
    expect(byName(checks, 'sorted grades').summary).toMatch(/acme \(60\) is listed above globex \(71.5\)/)
  })
})

describe('2: one question set and one set of weights per category', () => {
  it('passes employers holding every question their type asks, and reports each category with a fingerprint', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    addEmployer('globex', answersOf('school_or_district'))
    const check = guardrails.categoryConsistencyCheck(stored(), config, typeQuestions, '1.0.0')
    expect(check.ok).toBe(true)
    expect(check.lines.filter((l) => l.startsWith('ok  '))).toHaveLength(2)
    expect(check.lines[0]).toMatch(/config [0-9a-f]{10}, weights 1\.0\.0/)
  })

  it('fails an employer missing a type question it is asked, one scored with other weights, and one of an unknown type', () => {
    const answers = answersOf('hospital_or_health_system')
    delete answers.impact.hospital_main_role
    addEmployer('acme', answers)
    addEmployer('globex', answersOf('school_or_district'), 1_000_000, '0.9.0')
    addEmployer('mystery', answersOf('school_or_district', { impact: { organisation_type: 'none_found' } }))
    const check = guardrails.categoryConsistencyCheck(stored(), config, typeQuestions, '1.0.0')
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/3 off their category/)
    expect(check.lines.join('\n')).toMatch(/missing acme \(hospital_main_role\)/)
    expect(check.lines.join('\n')).toMatch(/weights globex \(weights 0\.9\.0\)/)
    expect(check.lines.join('\n')).toMatch(/type not in the configuration \(1\): mystery \(type none_found\)/)
  })

  it('does not ask a conditional question whose condition fails: a large staffing firm has no agency_standing, a public-good product no purpose_customers', () => {
    const staffing = answersOf('staffing_or_recruiting', { audit: { organisation_size: 'large_1000_plus' } })
    delete staffing.impact.agency_standing
    addEmployer('bigstaff', staffing)
    const software = answersOf('software_or_internet', { impact: { product_purpose: 'serves_public_good' } })
    delete software.impact.purpose_customers
    addEmployer('goodsoft', software)
    const small = answersOf('staffing_or_recruiting', { audit: { organisation_size: 'small_10_to_99' } })
    delete small.impact.agency_standing
    addEmployer('smallstaff', small)
    const check = guardrails.categoryConsistencyCheck(stored(), config, typeQuestions, '1.0.0')
    expect(check.ok).toBe(false)
    expect(check.lines.join('\n')).toMatch(/missing smallstaff \(agency_standing\)/)
    expect(check.lines.join('\n')).not.toMatch(/bigstaff|goodsoft/)
  })

  it('counts another type\'s fields as foreign (ignored by scoring), not as a failure', () => {
    addEmployer('acme', answersOf('hospital_or_health_system', { impact: { school_fee_band: 'free' } }))
    const check = guardrails.categoryConsistencyCheck(stored(), config, typeQuestions, '1.0.0')
    expect(check.ok).toBe(true)
    expect(check.lines[0]).toMatch(/holding another type's fields \(ignored by scoring\): 1/)
  })

  it('reads the hand answers merged in, as the scorer does', () => {
    const answers = answersOf('hospital_or_health_system')
    delete answers.impact.hospital_main_role
    addEmployer('acme', answers, 5_000)
    setHandAnswersForTesting({ acme: { savedAtMs: 5_000, answers: { impact: { hospital_main_role: 'community_general' } } } })
    expect(guardrails.categoryConsistencyCheck(stored(), config, typeQuestions, '1.0.0').ok).toBe(true)
  })
})

describe('3: only the current option sets', () => {
  it('passes current levels and fails a level or type the configuration no longer offers', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    expect(guardrails.optionSetsCheck(stored(), config, typeQuestions).ok).toBe(true)
    addEmployer('oldco', answersOf('hospital_or_health_system', { audit: { ownership_changes: 'bought_by_martians' }, impact: { purpose_hospital_or_health_system: 'nonprofit' } }))
    addEmployer('untyped', answersOf('school_or_district', { impact: { organisation_type: 'none_found' } }))
    const check = guardrails.optionSetsCheck(stored(), config, typeQuestions)
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/2 employers hold a level or type/)
    expect(check.lines.join('\n')).toMatch(/audit\.ownership_changes = bought_by_martians: 1 \(e\.g\. oldco\)/)
    expect(check.lines.join('\n')).toMatch(/impact\.purpose_hospital_or_health_system = nonprofit: 1/)
    expect(check.lines.join('\n')).toMatch(/impact\.organisation_type = none_found: 1 \(e\.g\. untyped\)/)
  })

  it('accepts the unknown token, a question\'s fallback and a renamed level listed in levelRenames', () => {
    const renamed = Object.entries(config.levelRenames ?? {})[0]
    const extra: Record<string, Record<string, unknown>> = { audit: { financial_health: 'unknown' } }
    if (renamed) {
      const [question, map] = renamed
      const part = (['audit', 'qualityOfLife', 'impact'] as const).find((score) => config.questions[score].some((q) => q.key === question))
      if (part) extra[part] = { ...(extra[part] ?? {}), [question]: Object.keys(map)[0] }
    }
    addEmployer('acme', answersOf('hospital_or_health_system', extra))
    expect(guardrails.optionSetsCheck(stored(), config, typeQuestions).ok).toBe(true)
  })
})

describe('4: one writing technique', () => {
  it('passes hand answers by workers and sessions and fails model answers and answers of no known writer', () => {
    addEmployer('worker co', answersOf('hospital_or_health_system', {}, 'worker'))
    addItem('worker co', 'hand-2026-10-24-hk-10', 'claude-hand:hk-10')
    addEmployer('session co', answersOf('hospital_or_health_system', {}, 'session'))
    addItem('session co', 'hand-2026-10-11-52644d', 'claude-hand:52644d')
    addEmployer('gemini co', answersOf('hospital_or_health_system', {}, 'model'))
    addItem('gemini co', 'batch-7', 'gemini-3.8-flash')
    addItem('gemini co', 'reapply-9', 'reapply', 1_000_900)   // a re-apply is not a writer
    addEmployer('orphan co', answersOf('hospital_or_health_system', {}, 'model'))
    const check = guardrails.writerKindsCheck(stored(), memory as never)
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/2 not written by the hand evidence pipeline/)
    const text = check.lines.join('\n')
    expect(text).toMatch(/ok {3}hand \(scoring worker\): 1/)
    expect(text).toMatch(/ok {3}hand \(Claude session\): 1/)
    expect(text).toMatch(/FAIL model: gemini-3\.8-flash: 1/)
    expect(text).toMatch(/FAIL unknown \(no batch item, answer not marked hand\): 1/)
    expect(text).toMatch(/examples: gemini co \(model: gemini-3\.8-flash\), orphan co/)
  })

  it('reads the writer kind from the answer marks and the item', () => {
    expect(guardrails.writerKind({ audit: { answered_by: 'hand', scored_by: 'worker' } }, undefined)).toBe('hand (scoring worker)')
    expect(guardrails.writerKind({ audit: { answered_by: 'hand' } }, { localId: 'hand-2026-10-24-hk-3', model: 'claude-hand:hk-3' })).toBe('hand (scoring worker)')
    expect(guardrails.writerKind({ audit: { answered_by: 'hand' } }, { localId: 'hand-2026-10-11-52644d', model: 'claude-hand:52644d' })).toBe('hand (Claude session)')
    expect(guardrails.writerKind({ audit: {} }, { localId: 'hand-2026-10-11-52644d', model: 'claude-hand:52644d' })).toBe('hand (item only, answer unmarked)')
    expect(guardrails.writerKind({ audit: {} }, { localId: 'b1', model: 'gemini-3.5-flash-lite' })).toBe('model: gemini-3.5-flash-lite')
  })
})

describe('8: at least 3 user-facing category chips for every evidence-scored employer', () => {
  it('passes legal lists (real categories, padded with none) and ignores employers the evidence pipeline did not score', () => {
    addEmployer('a co', answersOf('hospital_or_health_system', { impact: { chips: ['health_medtech_mental_care', 'education_skills_opportunity', 'none'] } }))
    addItem('a co', 'hand-2026-10-24-hk-10', 'claude-hand:hk-10')
    addEmployer('b co', answersOf('hospital_or_health_system', { impact: { chips: ['none', 'none', 'none'] } }, 'session'))
    addItem('b co', 'hand-2026-10-11-52644d', 'claude-hand:52644d')
    addEmployer('gemini co', answersOf('hospital_or_health_system', { impact: { chips: undefined } }, 'model'))   // unscored by the evidence system: not checked
    addItem('gemini co', 'batch-7', 'gemini-3.8-flash')
    const check = guardrails.chipsCheck(stored(), memory as never)
    expect(check.ok).toBe(true)
    expect(check.summary).toMatch(/2 evidence-scored employers \(of 3 stored scorecards\): 0 without/)
    expect(check.lines.join('\n')).toMatch(/2 of 2 evidence-scored employers hold a legal list; 1 with at least one real category/)
  })

  it('fails fewer than 3 chips, an unknown value, a repeated category and none stored, naming them', () => {
    const cases: Array<[string, unknown]> = [['two co', ['health_medtech_mental_care', 'none']], ['odd co', ['health_medtech_mental_care', 'none', 'sports']],
      ['twice co', ['health_medtech_mental_care', 'health_medtech_mental_care', 'none']], ['missing co', undefined]]
    for (const [key, chips] of cases) {
      addEmployer(key, answersOf('hospital_or_health_system', { impact: { chips } }))
      addItem(key, 'hand-2026-10-24-hk-10', 'claude-hand:hk-10')
    }
    const check = guardrails.chipsCheck(stored(), memory as never)
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/4 evidence-scored employers .*: 4 without at least 3 legal chips/)
    const text = check.lines.join('\n')
    expect(text).toMatch(/fewer than 3: 1/)
    expect(text).toMatch(/none stored: 1/)
    expect(text).toMatch(/examples: two co \(2 chips, at least 3 needed\)/)
    expect(check.fix).toMatch(/chips:/)
  })

  it('reads the hand answers overlay merged in', () => {
    addEmployer('overlay co', answersOf('hospital_or_health_system', { impact: { chips: undefined } }), 1_000_000)
    addItem('overlay co', 'hand-2026-10-24-hk-10', 'claude-hand:hk-10')
    setHandAnswersForTesting({ 'overlay co': { savedAtMs: 1_000_000, answers: { impact: { chips: ['health_medtech_mental_care', 'none', 'none'] } } } }, {})
    expect(guardrails.chipsCheck(stored(), memory as never).ok).toBe(true)
  })
})

describe('6 and 7: the scoring order and the locked formula', () => {
  it('pins the size bonus table, the formula text and its hash (the same on the Python side)', () => {
    expect([0, 1, 2, 3, 24, 25, 49, 50, 1000].map(guardrails.sizeBonus)).toEqual([-7, -7, -3, 0, 0, 3, 3, 7, 7])
    expect(guardrails.combinedScore(80, 60)).toBe(87)
    expect(guardrails.combinedScore(80, 1)).toBe(73)
    expect(guardrails.combinedFormulaText()).toBe('combined-score v1.0.0 | combined = adjusted + size_bonus(jobs) | adjusted = mid-rank percentile of the rank '
      + 'within its cause, read back on the pooled distribution of the causes for good (health_care, education, climate_environment, nonprofit_social, '
      + 'public_service, science_research, tech_for_good, arts_culture); ordinary_business, staffing_agency and unclear keep the rank as given | '
      + 'size_bonus = jobs>=50:+7; jobs>=25:+3; jobs>=3:+0; jobs>=2:-3; else:-7')
    // Pinned: python/tests/test_rank_db.py pins the same value. A change on one side without the other fails here.
    expect(guardrails.combinedFormulaHash()).toBe('6e21ae5db5733b3e4a03cf7f6bffa4a62d4d45a4b4c6717794dbd4885bf9bd7a')
  })

  it('passes an order whose first floor(2n/3) positions are scored or settled and whose rows obey the formula', () => {
    // n = 6 scored (4 ranked + 2 elsewhere) -> window 4.
    for (const key of ['top co', 'third co', 'fourth co', 'five co', 'x co', 'y co']) addEmployer(key, answersOf('hospital_or_health_system'))
    writeRankOrder([['top co', 99, 92, 376], ['clash co', 97, 90, 93], ['third co', 95, 88, 60], ['fourth co', 94, 87, 60], ['later co', 93, 86, 60]],
      { queueStatus: { 'clash co': 'settled: same-name', 'later co': 'never claimed' } })
    const [order, formula] = guardrails.rankOrderChecks(stored(), rankOrder, new Map())
    expect(order.ok).toBe(true)
    expect(order.summary).toMatch(/no gap: the first 4 ranked positions \(floor\(2n\/3\), n = 6\)/)
    expect(order.lines[0]).toMatch(/gap-free prefix 4/)
    expect(formula.ok).toBe(true)
  })

  it('computes the window as floor(2n/3)', () => {
    expect([0, 1, 2, 3, 4, 5, 14627].map(guardrails.scoringWindow)).toEqual([0, 0, 1, 2, 2, 3, 9751])
  })

  it('fails on a gap inside the window, with the first gap and the status counts, and ignores a gap below it', () => {
    for (const key of ['top co', 'low co', 'a co', 'b co', 'c co', 'd co']) addEmployer(key, answersOf('hospital_or_health_system'))   // n = 6, window 4
    writeRankOrder([['top co', 99, 92, 376], ['skipped co', 97, 90, 93], ['failed co', 96, 89, 93], ['low co', 95, 88, 60], ['below co', 90, 80, 60]],
      { queueStatus: { 'skipped co': 'never claimed', 'failed co': 'finished without a record (not-recorded)', 'below co': 'never claimed' } })
    const [order] = guardrails.rankOrderChecks(stored(), rankOrder, new Map())
    expect(order.ok).toBe(false)
    expect(order.summary).toMatch(/2 gaps in the first 4 ranked positions/)
    expect(order.summary).toMatch(/first: position 1 skipped co \(combined 97, 93 jobs, never claimed\)/)
    expect(order.lines.join('\n')).toMatch(/never claimed 1, finished without a record \(not-recorded\) 1/)
    expect(order.lines[0]).toMatch(/gap-free prefix 1/)
    expect(order.fix).toMatch(/score_queue/)
  })

  it('counts a renamed key as scored, and fails when the window is longer than the exported top', () => {
    for (const key of ['new name co', 'a co', 'b co']) addEmployer(key, answersOf('hospital_or_health_system'))   // n = 3, window 2
    writeRankOrder([['old name co', 99, 92, 376], ['gap co', 97, 90, 93]], { queueStatus: { 'gap co': 'never claimed' } })
    const renames = new Map([['old name co', 'new name co']])
    const [order] = guardrails.rankOrderChecks(stored(), rankOrder, renames)
    expect(order.ok).toBe(false)
    expect(order.summary).toMatch(/1 gaps in the first 2/)
    expect(guardrails.rankOrderChecks(stored(), rankOrder, new Map())[0].summary).toMatch(/2 gaps/)   // without the rename, the old key is a gap too
    for (const key of ['c co', 'd co', 'e co']) addEmployer(key, answersOf('hospital_or_health_system'))   // n = 6, window 4 > 2 exported
    const [longer] = guardrails.rankOrderChecks(stored(), rankOrder, renames)
    expect(longer.ok).toBe(false)
    expect(longer.summary).toMatch(/longer than the exported top 2/)
  })

  it('fails the formula lock on another formula version or hash, or a row off the formula', () => {
    addEmployer('top co', answersOf('hospital_or_health_system'))
    writeRankOrder([['top co', 99, 92, 376]], { formula: { version: '0.9.0' } })
    expect(guardrails.rankOrderChecks(stored(), rankOrder, new Map())[1].ok).toBe(false)
    writeRankOrder([['top co', 98, 92, 376]])   // 92 + 7 is 99, not 98
    const [, formula] = guardrails.rankOrderChecks(stored(), rankOrder, new Map())
    expect(formula.ok).toBe(false)
    expect(formula.summary).toMatch(/1 exported rows are not adjusted \+ sizeBonus\(jobs\)/)
    expect(formula.lines.join('\n')).toMatch(/top co: combined 98, adjusted 92 \+ bonus\(376 jobs\) 7/)
  })

  it('fails both checks when the rank export is missing', () => {
    const checks = guardrails.rankOrderChecks(stored(), rankOrder, new Map())
    expect(checks.map((c) => c.ok)).toEqual([false, false])
    expect(checks[0].summary).toMatch(/missing/)
  })
})

describe('the report and the dev-mode check', () => {
  it('runs every guardrail, throws a GuardrailError naming the failed ones, and is skipped in production', () => {
    addEmployer('acme', answersOf('hospital_or_health_system'))
    addItem('acme', 'hand-2026-10-24-hk-10', 'claude-hand:hk-10')
    writeReaderGrades(['acme'], [60])
    writeRankOrder([['acme', 99, 92, 376]])
    // The agreement check (AgreementGuardrail.ts) is last, and fails here: one employer has no evidence overall score to pair (2026-10-26).
    const report = guardrails.guardrailReport({ db: memory as never, config, production: false })
    const names = report.checks.map((c) => c.name)
    expect(names).toEqual(expect.arrayContaining(['reader grades', 'sorted grades', 'categories', 'option sets', 'one technique', 'category chips', 'scoring order', 'formula lock', 'medal order', 'medals shown (tray)', 'medals shown (agents)']))
    expect(names[names.length - 1]).toBe('agreement')
    expect(guardrails.formatGuardrailReport(report)).toMatch(new RegExp(`${report.checks.length} checks on 1 stored scorecards`))
    addEmployer('gemini co', answersOf('hospital_or_health_system', {}, 'model'))
    addItem('gemini co', 'batch-7', 'gemini-3.8-flash')
    let thrown: unknown
    try {
      guardrails.checkGuardrails({ db: memory as never, config, production: false })
    } catch (error) {
      thrown = error
    }
    expect(thrown).toBeInstanceOf(guardrails.GuardrailError)
    const message = (thrown as Error).message
    expect(message).toMatch(/3 failed \(reader grades, one technique, agreement\)/)
    expect(message).toMatch(/to fix: /)
    expect(message).toMatch(/guardrails\.md/)
    const skipped = guardrails.guardrailReport({ db: memory as never, config, production: true })
    expect(skipped.skipped).toBe('production')
    expect(guardrails.formatGuardrailReport(skipped)).toMatch(/Not checked/)
  }, 900_000)
})
