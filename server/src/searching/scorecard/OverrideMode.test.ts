// Override mode (npm run override; the owner, 2026-10-29): the dev-start version check warns instead of exiting, its failure
// goes to the banner's status, and only employers with a scorecard on the current pipeline are shown. In-memory database.
import { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let memory: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => memory, CACHE_DB_FILE: ':memory:' }))

const { exitOnScoringVersionMismatch, setCurrentVersionsForTesting, ensureVersionColumns } = await import('./ScoringVersions.js')
const { isHiddenByOverride, isOverrideMode, overrideStatus, resetOverrideForTesting } = await import('./OverrideMode.js')
const { isRedFlagHidden, forgetRedFlags } = await import('./RedFlagHiding.js')
const { setHandAnswersForTesting } = await import('./HandAnswers.js')
const { isUnloadedEmployer, setUnloadedEmployersForTesting, unloadedEmployerKeys } = await import('./UnloadedEmployers.js')

const NOW = { version: '9.129.0', weightsVersion: '1.1.2' }

function addEmployer(key: string, pipeline: string): void {
  const card = { promptVersion: '8.0', scorecardVersion: 'v11', answers: {}, scores: { audit: 50, impact: 50, qualityOfLife: 50 }, sources: [], dropped: 0, savedAtMs: 1 }
  memory.prepare('INSERT INTO scraped_employer_cache (employer_key, name, scorecard_json) VALUES (?, ?, ?)').run(key, key, JSON.stringify(card))
  ensureVersionColumns(memory)
  memory.prepare('UPDATE scraped_employer_cache SET scorecard_pipeline_version = ?, scorecard_weights_version = ? WHERE employer_key = ?').run(pipeline, NOW.weightsVersion, key)
}

beforeEach(() => {
  memory = new DatabaseSync(':memory:')
  memory.exec(`CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', scorecard_json TEXT NOT NULL DEFAULT '',
                 scorecard_prompt_version TEXT NOT NULL DEFAULT '');
               CREATE TABLE ai_batch_items (local_id TEXT NOT NULL, task TEXT NOT NULL, key TEXT NOT NULL, employer_name TEXT NOT NULL DEFAULT '',
                 prompt_version TEXT NOT NULL DEFAULT '8.0', prompt TEXT NOT NULL DEFAULT '', answer TEXT, error TEXT, answered_at_ms INTEGER,
                 applied_at_ms INTEGER, apply_error TEXT, pipeline_version TEXT, PRIMARY KEY (local_id, task, key));`)
  setCurrentVersionsForTesting(NOW)
  setHandAnswersForTesting({})
  resetOverrideForTesting()
  setUnloadedEmployersForTesting(null)
  forgetRedFlags()
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(console, 'log').mockImplementation(() => {})
})

afterEach(() => {
  delete process.env.OVERRIDE_MODE
  setCurrentVersionsForTesting(undefined)
  setHandAnswersForTesting(null)
  vi.restoreAllMocks()
})

describe('override mode', () => {
  it('is on only with OVERRIDE_MODE=1 and never on the live site', () => {
    expect(isOverrideMode()).toBe(false)
    process.env.OVERRIDE_MODE = '1'
    expect(isOverrideMode()).toBe(true)
    const before = process.env.NODE_ENV
    process.env.NODE_ENV = 'production'
    expect(isOverrideMode()).toBe(false)
    process.env.NODE_ENV = before
  })

  it('an employer on an older pipeline is left out and does not stop the server (the owner, 2026-11-02)', () => {
    addEmployer('current employer', '9.129.0')
    addEmployer('old employer', '9.100.0')
    const exit = vi.spyOn(process, 'exit').mockImplementation((() => undefined) as never)
    exitOnScoringVersionMismatch('at start', ['pipeline'])
    expect(exit).not.toHaveBeenCalled()
    expect([...unloadedEmployerKeys()]).toEqual(['old employer'])
    expect(isUnloadedEmployer('current employer')).toBe(false)
  })

  it('a loaded employer scored with other weights is a warning, not a stop (the owner, 2026-11-03)', () => {
    addEmployer('current employer', '9.129.0')
    memory.prepare("UPDATE scraped_employer_cache SET scorecard_weights_version = '0.0.1'").run()
    const exit = vi.spyOn(process, 'exit').mockImplementation((() => undefined) as never)
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    exitOnScoringVersionMismatch('at start', ['pipeline', 'weights'])
    expect(exit).not.toHaveBeenCalled()
    expect(overrideStatus().failures.map((f) => f.source)).toContain('ScoringVersions')
  })

  it('STRICT_START=1 brings the old stop back', () => {
    addEmployer('current employer', '9.129.0')
    memory.prepare("UPDATE scraped_employer_cache SET scorecard_weights_version = '0.0.1'").run()
    process.env.STRICT_START = '1'
    const exit = vi.spyOn(process, 'exit').mockImplementation((() => undefined) as never)
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    exitOnScoringVersionMismatch('at start', ['pipeline', 'weights'])
    delete process.env.STRICT_START
    expect(exit).toHaveBeenCalledWith(1)
  })

  it('shows only employers scored by the current pipeline', () => {
    addEmployer('current employer', '9.129.0')
    addEmployer('old employer', '9.100.0')
    expect(isHiddenByOverride('Old Employer')).toBe(false)   // override off: nothing hidden
    process.env.OVERRIDE_MODE = '1'
    expect(isHiddenByOverride('Current Employer')).toBe(false)
    expect(isHiddenByOverride('Old Employer')).toBe(true)
    expect(isHiddenByOverride('never scored')).toBe(true)
    expect(isRedFlagHidden('old employer')).toBe(true)       // search's hide check follows it
    expect(isRedFlagHidden('current employer')).toBe(false)
    expect(overrideStatus().shownEmployers).toBe(1)
  })
})
