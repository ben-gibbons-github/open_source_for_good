// Guardrails batch 2 (SafetyGuardrails.ts, guardrails.md "Batch 2"): the server-side checks on in-memory text and temp directories;
// nothing here opens the live database or the real caches.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  cleanImageCheck, dockerignoreMatches, hideRulesCheck, hideRulesFingerprint, hideRulesText, imageContextProblems, imageFilesPresent, NEVER_IN_IMAGE,
  pythonChecks, refuseLaunchOnSafetyFailure, renameLines, renamesResolveCheck, validNewName,
} from './SafetyGuardrails.js'

const REPO = path.resolve(__dirname, '../../../..')
let dir: string
beforeEach(() => { dir = mkdtempSync(path.join(tmpdir(), 'safety-guardrails-')) })
afterEach(() => { rmSync(dir, { recursive: true, force: true }) })

describe('10 renames resolve', () => {
  it('passes plain lines, capitals-only fixes and comments', () => {
    const check = renamesResolveCheck('# comment\nWorkable|Target|Target Group   # why\nGreenhouse|openai|OpenAI\nGreenhouse|Archer|Archer Aviation|https://boards.greenhouse.io/archer\n')
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('3 rename lines')
  })

  it('flags a chain (A -> B, B -> C) on the same source', () => {
    const check = renamesResolveCheck('Workable|Alpha|Beta\nWorkable|Beta|Gamma\n')
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('1 chains')
    expect(check.lines[0]).toContain('itself renamed')
  })

  it('does not call another source\'s line a chain', () => {
    expect(renamesResolveCheck('Workable|Alpha|Beta\nGreenhouse|Beta|Gamma\n').ok).toBe(true)
  })

  it('flags a cycle', () => {
    const check = renamesResolveCheck('Workable|Alpha|Beta\nWorkable|Beta|Alpha\n')
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('2 cycles')
  })

  it('flags twin lines with different targets, malformed lines, bad targets and non-link prefixes', () => {
    const check = renamesResolveCheck('Workable|Alpha|Beta\nWorkable|alpha|Gamma\nWorkable|OnlyTwo\nWorkable|Delta|12345\nWorkable|Eps|Epsilon|not-a-link\n')
    expect(check.ok).toBe(false)
    const text = check.lines.join('\n')
    expect(text).toContain('also renamed on line 1')
    expect(text).toContain('malformed line 3')
    expect(text).toContain('not a valid new name')
    expect(text).toContain('strands them')
  })

  it('counts targets that are employers with a scorecard', () => {
    const check = renamesResolveCheck('Workable|Alpha|Beta\n', new Set(['beta']))
    expect(check.summary).toContain("1 lines' targets are employers")
  })

  it('validates new names', () => {
    expect(validNewName('Target Group')).toBe(true)
    expect(validNewName('a')).toBe(false)
    expect(validNewName('12345')).toBe(false)
    expect(validNewName('x|y')).toBe(false)
    expect(validNewName('The United Firm | La Liga Defensora')).toBe(true)
    expect(validNewName('Anglian Water @one Alliance')).toBe(true)
    expect(validNewName('jobs@acme.com')).toBe(false)
    expect(validNewName('https://x.test')).toBe(false)
    expect(validNewName(' padded')).toBe(false)
  })

  it('a name with a spaced bar stays one field', () => {
    expect(renameLines('EURES|VluchtelingenWerk | Vrijwilligers|VluchtelingenWerk\n').lines[0].name).toBe('VluchtelingenWerk | Vrijwilligers')
  })

  it('the real renames file (10,000+ lines) parses with no malformed line beyond the ones the guardrail reports', () => {
    const text = readFileSync(path.resolve(REPO, 'server/data/employer-renames.txt'), 'utf8')
    const { lines } = renameLines(text)
    expect(lines.length).toBeGreaterThan(1000)
  })
})

describe('12 hide rules', () => {
  const lock = (fingerprint: string) => {
    const file = path.join(dir, 'lock.json')
    writeFileSync(file, JSON.stringify({ fingerprint }))
    return file
  }

  it('passes when the lock holds this code\'s fingerprint', () => {
    expect(hideRulesCheck(undefined, lock(hideRulesFingerprint())).ok).toBe(true)
  })

  it('fails on a changed lock, a missing lock and an unreadable one', () => {
    expect(hideRulesCheck(undefined, lock('0'.repeat(64))).ok).toBe(false)
    expect(hideRulesCheck(undefined, path.join(dir, 'none.json')).ok).toBe(false)
    const bad = path.join(dir, 'bad.json')
    writeFileSync(bad, '{')
    expect(hideRulesCheck(undefined, bad).ok).toBe(false)
  })

  it('counts the hidden employers of the stored answers', () => {
    const stored = [
      { key: 'a', savedAtMs: 0, weights: '', pipeline: '', answers: { audit: { legal_severity: 'severe', organisation_size: 'small_under_100' } } },
      { key: 'b', savedAtMs: 0, weights: '', pipeline: '', answers: { audit: { legal_severity: 'none_found' } } },
    ]
    const check = hideRulesCheck(stored, lock(hideRulesFingerprint()))
    expect(check.summary).toContain('1 hidden')
  })

  it('is the same fingerprint python/live_site.py has (the pinned golden; change both, then lock-hide-rules)', () => {
    expect(hideRulesFingerprint()).toBe('6ef3057793caa4fd4317a9c5633c27138416aa9e04c30f6c6b361cba956c4aa3')
    expect(hideRulesText()).toContain('"floors":[50,25,40]')
  })
})

describe('17 clean image', () => {
  it('the real Dockerfile and .dockerignore keep every dev-only path out of the build context', () => {
    const dockerfile = readFileSync(path.join(REPO, 'Dockerfile'), 'utf8')
    const ignore = readFileSync(path.join(REPO, '.dockerignore'), 'utf8')
    expect(imageContextProblems(dockerfile, ignore)).toEqual([])
    for (const p of NEVER_IN_IMAGE) expect(dockerignoreMatches(ignore.split('\n'), p), p).toBe(true)
    expect(cleanImageCheck({ repoRoot: REPO, production: false }).ok).toBe(true)
  })

  it('catches a missing ignore line, a negation and a COPY of python/', () => {
    const ignore = 'server/cache/*\n# python/vibe/ forgotten\npython/search_db/\n'
    expect(imageContextProblems('COPY server/ ./', ignore).join(' ')).toContain('python/vibe/ranks.sqlite')
    expect(imageContextProblems('COPY server/ ./', 'python/vibe/\npython/search_db/\nserver/cache/*\n!server/cache/dev_rank_order.json\n').join(' ')).toContain('dev_rank_order.json')
    expect(imageContextProblems('COPY python/ ./python', 'python/vibe/\npython/search_db/\nserver/cache/*\n').join(' ')).toContain('copies "python/"')
    expect(imageContextProblems('COPY . .', 'python/vibe/\npython/search_db/\nserver/cache/*\n').join(' ')).toContain('copies "."')
    expect(imageContextProblems('COPY --from=server-build /app/server/dist ./dist', 'python/vibe/\npython/search_db/\nserver/cache/*\n')).toEqual([])
  })

  it('matches .dockerignore patterns the way docker does', () => {
    expect(dockerignoreMatches(['**/node_modules'], 'server/node_modules/x/y.js')).toBe(true)
    expect(dockerignoreMatches(['server/cache/*'], 'server/cache/dev_a.json')).toBe(true)
    expect(dockerignoreMatches(['server/cache/*'], 'server/cache/sub/dev_a.json')).toBe(true)
    expect(dockerignoreMatches(['server/cache/*'], 'server/data/x.json')).toBe(false)
    expect(dockerignoreMatches(['server/cache/*', '!server/cache/keep.json'], 'server/cache/keep.json')).toBe(false)
  })

  it('the running image: finds dev files in a production directory and passes a clean one', () => {
    const server = path.join(dir, 'app', 'server')
    mkdirSync(path.join(server, 'cache'), { recursive: true })
    expect(imageFilesPresent(server)).toEqual([])
    writeFileSync(path.join(server, 'cache', 'dev_reader_grades.json'), '{}')
    mkdirSync(path.join(dir, 'app', 'python', 'vibe'), { recursive: true })
    const found = imageFilesPresent(server)
    expect(found).toContain('server/cache/dev_reader_grades.json')
    expect(found).toContain('python/vibe')
    const check = cleanImageCheck({ repoRoot: dir, serverDir: server, production: true })
    expect(check.ok).toBe(false)
    expect(cleanImageCheck({ repoRoot: dir, serverDir: server, production: false }).ok).toBe(true)
  })
})

describe('python checks result file', () => {
  const write = (extra: Record<string, unknown> = {}) => {
    const file = path.join(dir, 'guardrails_check.json')
    writeFileSync(file, JSON.stringify({ writtenAt: new Date(1_000_000).toISOString(), checks: [{ key: 'held', name: 'held-answer queue', ok: true, summary: '5 held', lines: [] }], ...extra }))
    return file
  }

  it('passes a fresh passing file and reports each check by name', () => {
    const checks = pythonChecks(write(), 1_000_000 + 60_000)
    expect(checks.map((c) => c.name)).toEqual(['held-answer queue'])
    expect(checks[0].ok).toBe(true)
  })

  it('fails a failing check with its fix, a stale file, a missing file and an empty one', () => {
    const failing = pythonChecks(write({ checks: [{ key: 'held', name: 'held-answer queue', ok: false, summary: '600 held', lines: ['FAIL x'], fix: 'review them' }] }), 1_000_000)
    expect(failing[0].ok).toBe(false)
    expect(failing[0].fix).toBe('review them')
    expect(pythonChecks(write(), 1_000_000 + 13 * 3_600_000)[0].summary).toContain('over 12 hours')
    expect(pythonChecks(path.join(dir, 'none.json'))[0].ok).toBe(false)
    expect(pythonChecks(write({ checks: [] }), 1_000_000)[0].ok).toBe(false)
  })
})

describe('the release gate', () => {
  const clean = () => {
    const server = path.join(dir, 'app', 'server')
    mkdirSync(server, { recursive: true })
    return server
  }
  const lock = (fingerprint = hideRulesFingerprint()) => {
    const file = path.join(dir, 'lock.json')
    writeFileSync(file, JSON.stringify({ fingerprint }))
    return file
  }

  it('does nothing outside production', () => {
    const exit = vi.fn()
    expect(refuseLaunchOnSafetyFailure(exit as never, { production: false })).toBeNull()
    expect(exit).not.toHaveBeenCalled()
  })

  it('launches when renames resolve, the hide rules are locked and the image is clean', () => {
    const renames = path.join(dir, 'renames.txt')
    writeFileSync(renames, 'Workable|Alpha|Beta\n')
    const exit = vi.fn()
    const log = vi.spyOn(console, 'log').mockImplementation(() => undefined)
    refuseLaunchOnSafetyFailure(exit as never, { production: true, renamesFile: renames, lockFile: lock(), repoRoot: dir, serverDir: clean() })
    log.mockRestore()
    expect(exit).not.toHaveBeenCalled()
  })

  it.each([
    ['a rename chain', 'Workable|Alpha|Beta\nWorkable|Beta|Gamma\n', undefined],
    ['unlocked hide rules', 'Workable|Alpha|Beta\n', '0'.repeat(64)],
  ])('refuses on %s', (_name, renamesText, badLock) => {
    const renames = path.join(dir, 'renames.txt')
    writeFileSync(renames, renamesText)
    const exit = vi.fn()
    const err = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    refuseLaunchOnSafetyFailure(exit as never, { production: true, renamesFile: renames, lockFile: lock(badLock), repoRoot: dir, serverDir: clean() })
    err.mockRestore()
    expect(exit).toHaveBeenCalledWith(1)
  })

  it('refuses when the image holds a dev export', () => {
    const server = clean()
    mkdirSync(path.join(server, 'cache'), { recursive: true })
    writeFileSync(path.join(server, 'cache', 'dev_rank_order.json'), '{}')
    const renames = path.join(dir, 'renames.txt')
    writeFileSync(renames, 'Workable|Alpha|Beta\n')
    const exit = vi.fn()
    const err = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    refuseLaunchOnSafetyFailure(exit as never, { production: true, renamesFile: renames, lockFile: lock(), repoRoot: dir, serverDir: server })
    err.mockRestore()
    expect(exit).toHaveBeenCalledWith(1)
  })
})
