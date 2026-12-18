// The re-balance asserts (RebalanceGuardrails.ts, 2026-10-26). Every test uses its own in-memory database and temp directories:
// server tests once wrote the live database, and the live weight files are never read for a write here.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync = new DatabaseSync(':memory:')   // the modules read it while they load, so it exists from the start
memory.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '')`)
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

import type { MedalRecord, UserFacingRecord } from './RebalanceGuardrails.js'
const rb = await import('./RebalanceGuardrails.js')
const { loadScorecardConfig, scoreScorecard, scorecardConfigDir } = await import('./CompanyScorecard.js')
const { getTypeQuestions } = await import('./ScoreLayer.js')
const { getEffectiveUnifiedCompanyAiScores } = await import('../SearchCompanyAiUnified.js')

const config = loadScorecardConfig()
const typeQuestions = getTypeQuestions()!
const VERSION = { version: '9.123.0', weightsVersion: '1.2.0' }
let dir: string

beforeEach(() => {
  dir = mkdtempSync(path.join(tmpdir(), 'rebalance-'))
  writeFileSync(path.join(dir, 'layer.json'), '{\n "weightsVersion": "1.2.0",\n "scores": {"impact": 1.5}\n}\n')
  writeFileSync(path.join(dir, 'category_balance.json'), '{"weightsVersion": "1.2.0", "target": 77.8}\n')
  writeFileSync(path.join(dir, 'display_layer.json'), '{"weightsVersion": "1.2.0", "audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]]}\n')
  writeFileSync(path.join(dir, 'scorecard.json'), '{"rebalance": {"audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]], "impact": [[0, 0], [100, 100]]}}\n')
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
})

/** The records a fit would have written for the three files as they are in `dir` (the same fingerprints the fit computes). */
function writeRecords(overrides: { medal?: Partial<MedalRecord> | null; user?: Partial<UserFacingRecord> | null } = {}): void {
  const medalFingerprint = rb.fileFingerprint(path.join(dir, 'layer.json'))!
  const medal: MedalRecord | null = overrides.medal === null ? null : {
    at: '2026-10-26T10:00:00+00:00', what: 'layer_refit apply', pipelineVersion: '9.123.0', weightsVersion: '1.2.0',
    fingerprint: medalFingerprint, census: { aligned: true, blockers: 0, check: 'census.py --check --strict' },
    ...(overrides.medal ?? {}),
  }
  const user = (file: string): UserFacingRecord => ({
    at: '2026-10-26T11:00:00+00:00', what: 'category_balance fit', pipelineVersion: '9.123.0', weightsVersion: '1.3.0',
    fingerprint: rb.fileFingerprint(path.join(dir, file))!, census: { aligned: true, blockers: 0, check: 'census.py --check --strict' },
    against: { medalAt: medal?.at ?? null, medalWeightsVersion: medal?.weightsVersion ?? null, medalFingerprint },
    ...(overrides.user ?? {}),
  })
  const userFacing: Record<string, UserFacingRecord> = overrides.user === null ? {} : {
    'category_balance.json': user('category_balance.json'),
    'display_layer.json': user('display_layer.json'),
  }
  writeFileSync(path.join(dir, rb.REBALANCE_FILE), JSON.stringify({ medal, userFacing }, null, 1))
}

describe('the fingerprint is the fit guard\'s (python/fit_guard.py)', () => {
  it('ignores the weightsVersion member and whitespace outside strings, and nothing else', () => {
    // The value python/fit_guard.py's fingerprint gives for this file (computed there, 2026-10-26).
    expect(rb.weightFingerprint('{"weightsVersion": "1.1.0", "x": [1.5, "a b"]}\n'))
      .toBe('603ff391f40fb1f71014c5e09a49281518e1e7d8aebffa9b64aefd7f1dd2b405')
    expect(rb.weightFingerprint('{\n "weightsVersion": "1.2.0",\n "x": [1.5, "a b"]\n}\n')).toBe(rb.weightFingerprint('{"x":[1.5,"a b"]}\n'))
    expect(rb.weightFingerprint('{"weightsVersion": "1.1.0", "x": 1}')).toBe(rb.weightFingerprint('{"x":1}'))
    expect(rb.weightFingerprint('{"x": 1}')).not.toBe(rb.weightFingerprint('{"x": 2}'))
  })

  it('minifies like the Python: whitespace kept inside strings, escapes respected', () => {
    expect(rb.minifyJson('{ "a b" : "c\\" d" ,\n "e" : 1 }')).toBe('{"a b":"c\\" d","e":1}')
  })
})

describe('R1 the medal re-balance', () => {
  it('fails with no medal record', () => {
    writeRecords({ medal: null })
    const check = rb.medalRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.summary).toMatch(/no medal re-balance on record/)
  })

  it('holds for a record fitted on an aligned pool, on the current pipeline, of the layer as it is', () => {
    writeRecords()
    expect(rb.medalRebalanceCheck({ dir, version: VERSION }).ok).toBe(true)
  })

  it('fails when the fit was off an aligned pool', () => {
    writeRecords({ medal: { census: { aligned: false, blockers: 4736, check: 'census.py --check --strict' } } })
    const check = rb.medalRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toMatch(/off an aligned pool/)
  })

  it('holds for a fit that read only the newest-version answers (the owner, 2026-11-04), and fails one that read a mixed pool', () => {
    writeRecords({ medal: { census: { aligned: false, blockers: 14592, latestOnly: true, check: 'fit reads newest-version answers only' } } })
    expect(rb.medalRebalanceCheck({ dir, version: VERSION }).ok).toBe(true)
    writeRecords({ medal: { census: { aligned: false, blockers: 14592, mixedPool: true } } })
    expect(rb.medalRebalanceCheck({ dir, version: VERSION }).ok).toBe(false)
  })

  it('fails on a pipeline version the record was not fitted on (align, then re-balance)', () => {
    writeRecords({ medal: { pipelineVersion: '9.122.1' } })
    const check = rb.medalRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toMatch(/current one is 9.123.0/)
  })

  it('fails when layer.json changed after the record (a change without a fit)', () => {
    writeRecords()
    writeFileSync(path.join(dir, 'layer.json'), '{\n "weightsVersion": "1.2.0",\n "scores": {"impact": 2.5}\n}\n')
    const check = rb.medalRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toMatch(/changed since its medal re-balance/)
  })

  it('does not mind a re-stamp of layer.json (a bump moves only the stamp)', () => {
    writeRecords()
    writeFileSync(path.join(dir, 'layer.json'), '{\n "weightsVersion": "1.3.0",\n "scores": {"impact": 1.5}\n}\n')
    expect(rb.medalRebalanceCheck({ dir, version: VERSION }).ok).toBe(true)
  })
})

describe('R2 the user-facing re-balance', () => {
  it('fails with no medal to follow, and with a layer missing its record', () => {
    writeRecords({ medal: null })
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).ok).toBe(false)
    writeRecords({ user: null })
    const check = rb.userFacingRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toMatch(/category_balance.json: no user-facing re-balance record/)
  })

  it('holds when each layer is fitted after the medal re-balance, against it, and is still the file it fitted', () => {
    writeRecords()
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).ok).toBe(true)
  })

  it('fails when a layer was fitted against an older medal re-balance', () => {
    writeRecords({ user: { against: { medalAt: '2026-10-01T00:00:00+00:00', medalWeightsVersion: '1.1.0', medalFingerprint: 'x' } } })
    const check = rb.userFacingRebalanceCheck({ dir, version: VERSION })
    expect(check.ok).toBe(false)
    expect(check.lines.join(' ')).toMatch(/fitted against another medal re-balance/)
  })

  it('fails when the layer was fitted before the medal re-balance it follows', () => {
    writeRecords({ user: { at: '2026-10-25T00:00:00+00:00' } })
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).lines.join(' ')).toMatch(/before the medal re-balance it follows/)
  })

  it('fails when its weights version is not after the medal\'s', () => {
    writeRecords({ user: { weightsVersion: '1.2.0' } })
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).lines.join(' ')).toMatch(/is not after the medal's 1.2.0/)
  })

  it('fails when the layer changed after the medal fit it was fitted against', () => {
    writeRecords()
    writeFileSync(path.join(dir, 'layer.json'), '{\n "weightsVersion": "1.2.0",\n "scores": {"impact": 9}\n}\n')
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).lines.join(' ')).toMatch(/not the one it was fitted against/)
  })

  it('fails when the layer file changed since its own record', () => {
    writeRecords()
    writeFileSync(path.join(dir, 'category_balance.json'), '{"weightsVersion": "1.2.0", "target": 60}\n')
    expect(rb.userFacingRebalanceCheck({ dir, version: VERSION }).lines.join(' ')).toMatch(/changed since its re-balance record/)
  })
})

describe('R3 one user-facing score on every output path', () => {
  /** A complete scored answer: the type's own questions at their first level, the every-employer questions, a clean record. */
  function answersOf(type: string): Record<string, any> {
    const own = typeQuestions.types[type]?.questions ?? []
    const levels = (field: string) => Object.keys(config.layer?.labels?.questions[field]?.names ?? {})
    return {
      audit: { answered_by: 'hand', organisation_size: 'medium_100_to_999', ownership_structure: 'nonprofit_or_charity', legal_severity: 'none_found' },
      qualityOfLife: { overall_sentiment: 'positive' },
      impact: { organisation_type: type, job_kind: 'hourly_frontline', labour_relations: 'none_shown', depth_of_need: 'serious_need', entity_kind: 'independent',
        essential_needs: 'bronze', chips: ['social_safety_housing_community', 'none', 'none'], ...Object.fromEntries(own.map((field) => [field, levels(field)[0] ?? 'none'])) },
    }
  }
  const TYPE = Object.keys(typeQuestions.types).find((t) => typeQuestions.types[t].group) ?? Object.keys(typeQuestions.types)[0]
  /** The employer record the server keeps for these answers: its stored scores are the scorecard's, rounded (the re-score's save). */
  const employer = (answers: Record<string, any>, over: Record<string, unknown> = {}) => {
    const scored = scoreScorecard(config, answers as never)
    return {
      name: 'fixture employer', promptVersion: '8.0', ai_summary: 'x', ai_impact_summary: 'x', employeeQualityOfLifeSummary: 'x',
      ai_score: Math.round(scored.audit), ai_red_flag_score: scored.auditPenaltyShare, ai_impact_score: Math.round(scored.impact),
      employeeQualityOfLifeScore: Math.round(scored.qualityOfLife), ...over,
    } as never
  }

  it('the tray (explainScorecard, the shown scores, the balance step) gives the user-facing Impact', () => {
    const e = employer(answersOf(TYPE))
    const actual = rb.outputPathValues(e, answersOf(TYPE), config)['medals.tray']
    const expected = rb.expectedPathValues(e)['medals.tray']
    expect(Math.abs(actual.impact - expected.impact)).toBeLessThanOrEqual(rb.SAME_SCORE_TOLERANCE)
    expect(actual.audit).toBe(expected.audit)
    expect(actual.qualityOfLife).toBe(expected.qualityOfLife)
  })

  it('the search index level reads the user-facing scores (2026-10-26): a display-layer or balance change moves it, so it agrees with the shown ones', () => {
    const e = employer(answersOf(TYPE), { employeeQualityOfLifeScore: 10 })
    const shown = getEffectiveUnifiedCompanyAiScores(e as never)
    const shownMean = (shown.qualityOfLifeScore + shown.auditScore + shown.impactScore) / 3
    expect(rb.outputPathValues(e, answersOf(TYPE), config)['search.index'].mean).toBeCloseTo(shownMean, 0)
    expect(rb.pathProblems([{ key: 'fixture employer', employer: e, answers: answersOf(TYPE) }], config).problems.filter((p) => p.includes('search.index'))).toEqual([])
  })

  it('the source check passes when every output path calls the user-facing function and none asks for raw', () => {
    expect(rb.outputSourceProblems(() => 'const s = getEffectiveUnifiedCompanyAiScores(employer)')).toEqual([])
  })

  it('the source check fails on a path that does not call it, or asks for the raw scores', () => {
    const read = (file: string) => (file.endsWith('SearchUtils.ts') ? 'const s = getEffectiveUnifiedCompanyAiScores(e, { raw: true })'
      : file.endsWith('metrics.ts') ? 'nothing here' : 'const s = getEffectiveUnifiedCompanyAiScores(e)')
    const problems = rb.outputSourceProblems(read)
    expect(problems.some((p) => p.includes('SearchUtils.ts') && p.includes('raw'))).toBe(true)
    expect(problems.some((p) => p.includes('metrics.ts') && p.includes('does not read'))).toBe(true)
  })

  it('samples the employers the cache holds, evenly spaced in key order', () => {
    const stored = ['c', 'a', 'b', 'd'].map((key) => ({ key, savedAtMs: 1, answers: {}, weights: '', pipeline: '' }))
    const got = rb.sampleEmployers(stored, (key) => (key === 'b' ? null : employer(answersOf(TYPE), { name: key })), 2)
    expect(got.map((s) => s.key)).toEqual(['a', 'c'])
  })

  it('the release gate refuses on a missing medal re-balance and passes on a complete one', () => {
    writeRecords({ medal: null })
    const exits: number[] = []
    rb.refuseLaunchOnRebalance({ exit: (code) => { exits.push(code) }, production: true, dir, version: VERSION })
    expect(exits).toEqual([1])
    writeRecords()
    const checks = rb.refuseLaunchOnRebalance({ exit: (code) => { exits.push(code) }, production: true, dir, version: VERSION })
    expect(checks?.every((c) => c.ok)).toBe(true)
    expect(exits).toEqual([1])
  })

  it('does nothing outside production', () => {
    expect(rb.refuseLaunchOnRebalance({ production: false, dir, version: VERSION })).toBeNull()
  })

  // 2026-10-26: the surfaces (every user-facing surface shows the same scores; the owner's ask)
  it('every surface names feed files that exist, and every client payload module reads no raw or pre-balance score', () => {
    expect(rb.clientPayloadProblems()).toEqual([])
    expect(rb.USER_FACING_SURFACES.map((surface) => surface.id)).toEqual(expect.arrayContaining(['search.index', 'ui.jobTile', 'ui.employerTile', 'ui.badges', 'ui.categoryTiles', 'medals.tray']))
  })

  it('the static guard fails on a raw read in a client payload module, and ignores comments', () => {
    const read = (file: string) => (file.endsWith('metrics.ts') ? 'const x = getEffectiveUnifiedCompanyAiScores(e, { raw: true })\n// employer.ai_score in a comment is fine'
      : 'const y = getEffectiveUnifiedCompanyAiScores(e)')
    const problems = rb.clientPayloadProblems((file) => (rb.CLIENT_PAYLOAD_MODULES.includes(file as never) || rb.USER_FACING_SURFACES.some((surface) => surface.feeds.includes(file)) ? read(file) : 'text'))
    expect(problems.some((p) => p.includes('metrics.ts') && p.includes('raw'))).toBe(true)
    expect(problems.some((p) => p.includes('comment'))).toBe(false)
  })

  it('a fixture employer gives the same user-facing scores on every surface', () => {
    const answers = answersOf(TYPE)
    const e = employer(answers, { employeeQualityOfLifeScore: 40, ai_score: 35 })
    const actual = rb.outputPathValues(e, answers, config)
    const expected = rb.expectedPathValues(e)
    for (const surface of rb.USER_FACING_SURFACES) {
      for (const [field, want] of Object.entries(expected[surface.id])) {
        const got = actual[surface.id]?.[field]
        expect(got, `${surface.id}.${field}`).toBeDefined()
        if (field === 'verdict') expect(got, `${surface.id}.${field}`).toBe(want)
        else expect(Math.abs(got - want), `${surface.id}.${field}`).toBeLessThanOrEqual(rb.SAME_SCORE_TOLERANCE)
      }
    }
    const sample = [{ key: 'fixture employer', employer: e, answers }]
    expect(rb.pathProblems(sample, config).problems).toEqual([])
  })
})

// 2026-10-26, R4: one curve for every employer (the owner: "the user facing re-balancing is applied equally to all employers
// regardless of type"; the category balance is not part of it).
describe('R4 one curve for every employer', () => {
  const { curveConfigProblems, curveDataProblems, curveCheck, readCurveKnots } = rb
  const unified = getEffectiveUnifiedCompanyAiScores
  const realDir = scorecardConfigDir()
  const declaredTypes = Object.keys(typeQuestions.types)

  /** A fixture employer of `type` with the given pre-curve Org Health and QoL (its stored scores, the same for every type). */
  const fixture = (type: string, audit: number, qol: number) => {
    const answers = {
      audit: { answered_by: 'hand', organisation_size: 'medium_100_to_999', ownership_structure: 'nonprofit_or_charity', legal_severity: 'none_found' },
      qualityOfLife: { overall_sentiment: 'positive' },
      impact: { organisation_type: type, job_kind: 'hourly_frontline', labour_relations: 'none_shown', depth_of_need: 'serious_need', entity_kind: 'independent',
        essential_needs: 'bronze', chips: ['social_safety_housing_community', 'none', 'none'] },
    }
    const employer = {
      name: `fixture ${type} ${audit} ${qol}`, promptVersion: '8.0', ai_summary: 'x', ai_impact_summary: 'x', employeeQualityOfLifeSummary: 'x',
      ai_score: audit, ai_red_flag_score: 0, ai_impact_score: 50, employeeQualityOfLifeScore: qol,
    }
    return { key: employer.name, employer: employer as never, answers: answers as Record<string, any> }
  }

  it('the real configuration and code hold one curve for every employer', () => {
    expect(curveConfigProblems(realDir)).toEqual([])
  })

  it('fails a curve of its own for one type or category in display_layer.json, and a score with no curve', () => {
    const problems = curveConfigProblems(dir, (file) => (file.endsWith('display_layer.json')
      ? '{"audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]], "retail_or_grocery": [[0, 0], [100, 50]]}'
      : file.endsWith('scorecard.json') ? '{"rebalance": {"audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]], "impact": [[0, 0], [100, 100]]}}'
      : null), () => null)
    expect(problems.some((p) => p.includes('"retail_or_grocery" is a curve of its own'))).toBe(true)
    const missing = curveConfigProblems(dir, (file) => (file.endsWith('display_layer.json') ? '{"audit": [[0, 0], [100, 100]]}'
      : file.endsWith('scorecard.json') ? '{"rebalance": {"audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]], "impact": [[0, 0], [100, 100]]}}' : null), () => null)
    expect(missing.some((p) => p.includes('display_layer.json qualityOfLife: no curve'))).toBe(true)
  })

  it('fails a rebalance keyed by a type inside scorecard.json', () => {
    const read = (file: string) => (file.endsWith('scorecard.json') ? '{"rebalance": {"audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]], "impact": [[0, 0], [100, 100]], "research_institute": [[0, 0], [100, 80]]}}'
      : readFileSync(path.join(realDir, path.basename(file)), 'utf8'))
    expect(curveConfigProblems(realDir, read, () => null).some((p) => p.includes('"research_institute" is a curve of its own'))).toBe(true)
  })

  it('fails code that branches the curve on a type or category, and a score not run through it', () => {
    const source = (file: string) => {
      if (file.endsWith('DisplayLayer.ts')) return 'export function displayScore(name, value) {\n  if (organisation_type === "research_institute") return value\n}\n'
      if (file.endsWith('CompanyScorecard.ts')) return 'export function rebalanced(config, score, value) {\n  return value\n}\n'
      if (file.endsWith('SearchCompanyAiUnified.ts')) return "export function getEffectiveUnifiedCompanyAiScores(e) {\n  const a = displayScore('audit', 1)\n  return a\n}\n"
      return null
    }
    const problems = curveConfigProblems(realDir, (file) => readFileSync(path.join(realDir, path.basename(file)), 'utf8'), source)
    expect(problems.some((p) => p.includes('DisplayLayer.ts: the curve branches on a type or category'))).toBe(true)
    expect(problems.some((p) => p.includes('qualityOfLife does not go through the user-facing curve'))).toBe(true)
  })

  it('the data: employers of several types with the same pre-curve scores show the same curve, and a wrong curve is caught', () => {
    const types = declaredTypes.slice(0, 3)
    expect(types.length).toBe(3)
    const samples = types.flatMap((type) => [fixture(type, 47, 62), fixture(type, 63, 39)])
    const knots = readCurveKnots(realDir)!
    const right = curveDataProblems(samples, knots, true)
    expect(right.problems).toEqual([])
    expect(right.compared).toBe(6)
    expect(right.groups).toBeGreaterThan(0)
    // The shown score is the curve of the pre-curve score: a different curve on the same samples is a difference.
    const wrong = curveDataProblems(samples, { audit: [[0, 0], [100, 100]], qualityOfLife: [[0, 0], [100, 100]] } as never, true)
    expect(wrong.problems.length).toBeGreaterThan(0)
  })

  it('the data: the same pre-curve score gives the same shown score whatever the type, and the curve is off when the layer is', () => {
    const [a, b] = declaredTypes.slice(0, 2)
    const samples = [fixture(a, 50, 60), fixture(b, 50, 60)]
    const shown = samples.map((s) => unified(s.employer as never))
    expect(shown[0].auditScore).toBe(shown[1].auditScore)
    expect(shown[0].qualityOfLifeScore).toBe(shown[1].qualityOfLifeScore)
    expect(curveDataProblems(samples, readCurveKnots(realDir)!, false).problems).not.toEqual([])
  })

  it('the check passes on the real config with a sample across the declared types, and fails when the samples differ from the curve', () => {
    const stored = declaredTypes.slice(0, 4).map((type, i) => ({ key: `k${i}`, savedAtMs: 1, answers: fixture(type, 40 + i, 60).answers as never, weights: '', pipeline: '' }))
    const employerFor = (key: string) => fixture(declaredTypes[Number(key.slice(1))], 40 + Number(key.slice(1)), 60).employer as never
    const ok = curveCheck(stored, { dir: realDir, employerFor })
    expect(ok.ok).toBe(true)
    expect(ok.summary).toContain('4 organisation types')
    // A fixture directory whose display layer is not the one the code applies: the data part catches it.
    writeFileSync(path.join(dir, 'display_layer.json'), '{"weightsVersion": "1.2.0", "audit": [[0, 0], [100, 100]], "qualityOfLife": [[0, 0], [100, 100]]}\n')
    const bad = curveCheck(stored, { dir, employerFor })
    expect(bad.ok).toBe(false)
    expect(bad.lines.some((line) => line.includes('shown'))).toBe(true)
  })
})
