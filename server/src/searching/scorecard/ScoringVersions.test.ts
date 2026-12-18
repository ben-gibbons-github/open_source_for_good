// The dev server's scoring-version check and the versions saved with each scorecard (ScoringVersions.ts; the owner,
// 2026-10-24). Every test uses its own in-memory database: server tests once wrote the live one.
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

const { checkScoringVersions, formatVersionReport, ScoringVersionError, stampAnswerVersions, versionFileProblems, boundItemVersion,
  setCurrentVersionsForTesting, loadedWeightsVersion, ensureVersionColumns } = await import('./ScoringVersions.js')
const { saveEmployerScorecard, getEmployerScorecardVersions, clearEmployerScorecard } = await import('./EmployerScorecardStore.js')
const { setHandAnswersForTesting } = await import('./HandAnswers.js')

const NOW = { version: '9.118.0', weightsVersion: '1.0.0' }

function freshDb(): DatabaseSync {
  const db = new DatabaseSync(':memory:')
  db.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '',
             scorecard_prompt_version TEXT NOT NULL DEFAULT '');
           CREATE TABLE ai_batch_items (local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, employer_name TEXT NOT NULL DEFAULT '',
             prompt_version TEXT NOT NULL DEFAULT '8.0', prompt TEXT NOT NULL DEFAULT '', answer TEXT, error TEXT, answered_at_ms INTEGER,
             applied_at_ms INTEGER, apply_error TEXT, pipeline_version TEXT, PRIMARY KEY (local_id, task, key));`)
  return db
}

function card(savedAtMs: number) {
  return { promptVersion: '8.0', scorecardVersion: 'v11', answers: {}, scores: { audit: 50, impact: 50, qualityOfLife: 50 }, sources: [], dropped: 0, savedAtMs } as never
}

function addEmployer(key: string, savedAtMs: number, pipeline?: string, weights?: string): void {
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, name, scorecard_json) VALUES (?, ?, ?)').run(key, key, JSON.stringify(card(savedAtMs)))
  if (pipeline !== undefined) {
    ensureVersionColumns(memory)
    memory.prepare('UPDATE scraped_employer_cache SET scorecard_pipeline_version = ?, scorecard_weights_version = ? WHERE employer_key = ?').run(pipeline, weights ?? '', key)
  }
}

function addItem(key: string, localId: string, appliedAtMs: number, version: string, error: string | null = null): void {
  memory.prepare(`INSERT INTO ai_batch_items (local_id, task, key, answer, applied_at_ms, apply_error, pipeline_version) VALUES (?, 'company-ai', ?, '{}', ?, ?, ?)`)
    .run(localId, key, appliedAtMs, error, version)
}

beforeEach(() => {
  memory = freshDb()
  setCurrentVersionsForTesting(NOW)
  setHandAnswersForTesting({}, {})
})
afterEach(() => {
  setCurrentVersionsForTesting(undefined)
  setHandAnswersForTesting(null)
})

describe('the dev-mode startup check', () => {
  it('passes when every scorecard is on the current pipeline and weights versions', () => {
    addEmployer('acme', 1000, '9.118.0', '1.0.0')
    addEmployer('globex', 2000, '9.118.0', '1.0.0')
    const report = checkScoringVersions({ db: memory, production: false, problems: [] })
    expect(report.checked).toBe(2)
    expect(report.mismatches).toEqual([])
  })

  it('throws on a pipeline mismatch, naming the key and both versions', () => {
    addEmployer('acme', 1000, '9.118.0', '1.0.0')
    addEmployer('initech', 2000, '9.99.2', '1.0.0')
    let thrown: unknown
    try {
      checkScoringVersions({ db: memory, production: false, problems: [] })
    } catch (error) {
      thrown = error
    }
    expect(thrown).toBeInstanceOf(ScoringVersionError)
    const report = (thrown as InstanceType<typeof ScoringVersionError>).report
    expect(report.mismatches).toEqual([{ key: 'initech', kind: 'pipeline', stored: '9.99.2', current: '9.118.0' }])
    expect((thrown as Error).message).toMatch(/initech: pipeline 9\.99\.2 \(current 9\.118\.0\)/)
    expect((thrown as Error).message).toMatch(/re-records/)
  })

  it('throws on a weights mismatch (and an unstamped one)', () => {
    addEmployer('acme', 1000, '9.118.0', '0.9.0')
    addEmployer('globex', 2000, '9.118.0', '')
    expect(() => checkScoringVersions({ db: memory, production: false, problems: [] })).toThrow(/weights 0\.9\.0 \(current 1\.0\.0\)[\s\S]*globex: weights \(none\)/)
    // The pipeline-only stage (before the re-score has stamped the weights) passes them.
    expect(checkScoringVersions({ db: memory, production: false, problems: [], kinds: ['pipeline'] }).mismatches).toEqual([])
  })

  it('compares MAJOR.MINOR.PATCH and pre-release exactly: a -partial answer is not on the version', () => {
    addEmployer('acme', 1000, '9.118.0-partial', '1.0.0')
    addEmployer('globex', 2000, '9.118.1', '1.0.0')
    expect(() => checkScoringVersions({ db: memory, production: false, problems: [] })).toThrow(ScoringVersionError)
  })

  it('throws when the version files are wrong, even with every scorecard on them', () => {
    addEmployer('acme', 1000, '9.118.0', '1.0.0')
    const problems = versionFileProblems(NOW, { repo: { version: '9.119.0', weightsVersion: '1.0.0' }, files: { 'layer.json': '1.0.0', 'display_layer.json': '0.9.0' } })
    expect(problems.join('\n')).toMatch(/python\/pipeline_version\.py says 9\.119\.0[\s\S]*display_layer\.json carries weights 0\.9\.0/)
    expect(() => checkScoringVersions({ db: memory, production: false, problems })).toThrow(/version files/)
    expect(versionFileProblems(null)[0]).toMatch(/missing/)
    expect(versionFileProblems(NOW, { repo: { version: '9.118.0', weightsVersion: '1.0.0' }, files: { 'layer.json': '1.0.0' } })).toEqual([])
  })

  it('is skipped on the live site (production)', () => {
    addEmployer('initech', 2000, '9.2.1', '')
    const report = checkScoringVersions({ db: memory, production: true, problems: [] })
    expect(report.skipped).toBe('production')
    expect(formatVersionReport(report)).toMatch(/Not checked/)
  })

  it('reports counts by kind and at most 20 example keys', () => {
    for (let i = 0; i < 30; i += 1) addEmployer(`e${i}`, i + 1, i % 2 ? '9.99.2' : '9.65.0', '')
    const message = (() => { try { checkScoringVersions({ db: memory, production: false, problems: [] }) } catch (e) { return (e as Error).message } return '' })()
    expect(message).toMatch(/pipeline: 30 by stored version: (9\.99\.2 15, 9\.65\.0 15|9\.65\.0 15, 9\.99\.2 15)/)
    expect(message).toMatch(/weights: 30 by stored version: \(none\) 30/)
    expect(message).toMatch(/examples \(20 of 60\)/)
    expect(message.split('\n').filter((line) => /^ {4}e\d+:/.test(line))).toHaveLength(20)
  })
})

describe('the pipeline version a stored answer is on', () => {
  it('is the census version for an answer it read (bound to savedAtMs), else the version of the item that wrote it', () => {
    addEmployer('hand co', 5000)
    addEmployer('model co', 7000)
    addEmployer('old hand', 9000)
    addItem('hand co', 'hand-1', 5002, '9.99.2+prompt8.scorecard11.research5')
    addItem('model co', 'jsfg-1', 1000, '9.2.1+prompt8.scorecard11.research5')
    addItem('model co', 'jsfg-2', 7003, '9.13.0+prompt8.scorecard11.research5')
    addItem('model co', 'jsfg-3', 9000, '9.50.0+prompt8', 'unparseable answer')
    addItem('old hand', 'hand-2', 9001, '9.65.0+prompt8')
    setHandAnswersForTesting({}, { 'hand co': { savedAtMs: 5000, pipelineVersion: '9.118.0' }, 'old hand': { savedAtMs: 1, pipelineVersion: '9.118.0' } })
    expect(stampAnswerVersions(memory)).toEqual({ checked: 3, stamped: 3 })
    const stored = (key: string) => (memory.prepare('SELECT scorecard_pipeline_version AS v FROM scraped_employer_cache WHERE employer_key = ?').get(key) as { v: string }).v
    expect(stored('hand co')).toBe('9.118.0')        // promoted by the census
    expect(stored('model co')).toBe('9.13.0')        // the item applied just after its save; a failed apply never wrote it
    expect(stored('old hand')).toBe('9.65.0')        // the census read another stored answer: its item's version
    expect(stampAnswerVersions(memory).stamped).toBe(0)
  })

  it('falls back to the last good item, and to none without items', () => {
    expect(boundItemVersion([{ appliedAtMs: 10, version: '9.1.0', failed: false }, { appliedAtMs: 20, version: '9.2.0', failed: true }], 100_000_000)).toBe('9.1.0')
    expect(boundItemVersion(undefined, 5)).toBe('')
  })
})

describe('saving a scorecard stamps both versions', () => {
  it('stamps the applying item\'s pipeline version and the loaded weights; keep leaves them; clearing empties them', () => {
    addEmployer('acme', 1000)
    saveEmployerScorecard('acme', card(2000), { pipelineVersion: '9.118.0+prompt8.scorecard11.research5' })
    expect(getEmployerScorecardVersions('acme')).toEqual({ pipelineVersion: '9.118.0', weightsVersion: loadedWeightsVersion() })
    expect(loadedWeightsVersion()).toMatch(/^\d+\.\d+\.\d+$/)
    saveEmployerScorecard('acme', card(2000), { pipelineVersion: '9.2.1', weightsVersion: '0.1.0', keep: true })
    expect(getEmployerScorecardVersions('acme')).toEqual({ pipelineVersion: '9.118.0', weightsVersion: loadedWeightsVersion() })
    // A re-score's save (no item given): the item bound to its savedAtMs.
    addItem('acme', 'hand-9', 2001, '9.110.0+prompt8')
    saveEmployerScorecard('acme', card(2000), { weightsVersion: '1.2.0' })
    expect(getEmployerScorecardVersions('acme')).toEqual({ pipelineVersion: '9.110.0', weightsVersion: '1.2.0' })
    clearEmployerScorecard('acme')
    expect(getEmployerScorecardVersions('acme')).toBeNull()
    expect((memory.prepare('SELECT scorecard_pipeline_version AS p, scorecard_weights_version AS w FROM scraped_employer_cache').get() as { p: string; w: string })).toEqual({ p: '', w: '' })
  })
})
