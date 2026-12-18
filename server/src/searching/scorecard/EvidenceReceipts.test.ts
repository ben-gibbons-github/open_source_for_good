/**
 * Evidence receipts (2026-10-26): the codes recompute the way python/evidence_gateway.py makes them (the golden values are the
 * Python tool's own, pinned in test_evidence_gateway.py), and the check passes, fails and counts as the owner set it.
 */
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { afterAll, describe, expect, it } from 'vitest'
import { openedInSession, receiptCode, readGatewaySecret, receiptsCheck } from './EvidenceReceipts.js'

const SECRET = Buffer.from(Array.from({ length: 32 }, (_, i) => i))
const CUTOFF = 1000
const dirs: string[] = []
afterAll(() => { for (const dir of dirs) rmSync(dir, { recursive: true, force: true }) })

/** The cache database and the receipts log, in memory, with the tables the check reads. */
function fixture() {
  const cache = new DatabaseSync(':memory:')
  cache.exec(`CREATE TABLE ai_batch_items (local_id TEXT, task TEXT, key TEXT, answer TEXT, answered_at_ms INTEGER);
    CREATE TABLE ai_batch_review (local_id TEXT, task TEXT, key TEXT, status TEXT, reviewed_at_ms INTEGER)`)
  const log = new DatabaseSync(':memory:')
  log.exec(`CREATE TABLE sessions (session TEXT PRIMARY KEY, who TEXT, started_at_ms INTEGER);
    CREATE TABLE printed_items (session TEXT, who TEXT, key TEXT, item INTEGER, text_sha TEXT, code TEXT, printed_at_ms INTEGER);
    CREATE TABLE answer_receipts (local_id TEXT, key TEXT, session TEXT, who TEXT, cited TEXT, codes TEXT, recorded_at_ms INTEGER, PRIMARY KEY (local_id, key));
    CREATE TABLE review_receipts (local_id TEXT, kind TEXT, key TEXT, session TEXT, who TEXT, required TEXT, codes TEXT, recorded_at_ms INTEGER,
      PRIMARY KEY (local_id, key, kind))`)
  return { cache, log }
}

function printItem(log: DatabaseSync, session: string, key: string, n: number, sha: string) {
  log.prepare('INSERT INTO printed_items VALUES (?, ?, ?, ?, ?, ?, ?)').run(session, 'hk-1', key, n, sha, receiptCode(SECRET, session, key, n, sha), 1)
  return receiptCode(SECRET, session, key, n, sha)
}

function storeAnswer(cache: DatabaseSync, log: DatabaseSync, localId: string, key: string, session: string, cited: number[], codes: Record<string, string>, atMs: number) {
  cache.prepare('INSERT INTO ai_batch_items VALUES (?, ?, ?, ?, ?)').run(localId, 'company-ai', key, '{}', atMs)
  log.prepare('INSERT INTO answer_receipts VALUES (?, ?, ?, ?, ?, ?, ?)').run(localId, key, session, 'hk-1', JSON.stringify(cited), JSON.stringify(codes), atMs)
}

describe('receipt codes', () => {
  it('match the Python tool (python/evidence_gateway.py code_for) on the golden inputs', () => {
    expect(receiptCode(SECRET, 'S1', 'key one', 83, 'ab'.repeat(32))).toBe('ufgnbo')
    expect(receiptCode(SECRET, 'S1', 'key one', 84, 'ab'.repeat(32))).toBe('opovml')
    expect(receiptCode(SECRET, 'Sx', 'key one', 3, '00'.repeat(32))).toBe('q6ypsc')
  })

  it('verify only for the session and key they were printed in', () => {
    const { log } = fixture()
    log.prepare('INSERT INTO sessions VALUES (?, ?, ?)').run('S1', 'hk-1', 1)
    const sha = 'cd'.repeat(32)
    const code = printItem(log, 'S1', 'k1', 5, sha)
    expect(openedInSession(log, SECRET, 'S1', 'k1', 5, code)).toBe(true)
    expect(openedInSession(log, SECRET, 'S2', 'k1', 5, code)).toBe(false)   // another session
    expect(openedInSession(log, SECRET, 'S1', 'k2', 5, code)).toBe(false)   // another employer
    expect(openedInSession(log, SECRET, 'S1', 'k1', 6, code)).toBe(false)   // another item
    expect(openedInSession(log, SECRET, 'S1', 'k1', 5, 'zzzzzz')).toBe(false)   // forged
  })
})

describe('evidence receipts check', () => {
  it('passes when every cited item of a cutover answer was opened in its session', () => {
    const { cache, log } = fixture()
    log.prepare('INSERT INTO sessions VALUES (?, ?, ?)').run('S1', 'hk-1', 1)
    const c83 = printItem(log, 'S1', 'k1', 83, 'aa'.repeat(32))
    storeAnswer(cache, log, 'hand-1', 'k1', 'S1', [83], { 83: c83 }, CUTOFF + 1)
    const check = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('1 hand answer(s) from the cutover: 1 with verified receipts')
  })

  it('fails a forged code, an unopened item and a missing receipt, and names the command', () => {
    const { cache, log } = fixture()
    log.prepare('INSERT INTO sessions VALUES (?, ?, ?)').run('S1', 'hk-1', 1)
    printItem(log, 'S1', 'k1', 83, 'aa'.repeat(32))
    storeAnswer(cache, log, 'hand-forged', 'k1', 'S1', [83], { 83: 'zzzzzz' }, CUTOFF + 1)
    storeAnswer(cache, log, 'hand-unopened', 'k1', 'S1', [84], { 84: 'zzzzzz' }, CUTOFF + 2)
    cache.prepare('INSERT INTO ai_batch_items VALUES (?, ?, ?, ?, ?)').run('hand-none', 'company-ai', 'k1', '{}', CUTOFF + 3)
    const check = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('3 hand answer(s) from the cutover: 0 with verified receipts')
    expect(check.lines.some((line) => line.includes('hand-forged') && line.includes('do not match'))).toBe(true)
    expect(check.lines.some((line) => line.includes('hand-none') && line.includes('no receipts stored'))).toBe(true)
    expect(check.fix).toContain('evidence_gateway.py')
  })

  it('counts answers written before the cutover as written before receipts, not failed', () => {
    const { cache, log } = fixture()
    cache.prepare('INSERT INTO ai_batch_items VALUES (?, ?, ?, ?, ?)').run('hand-old', 'company-ai', 'k1', '{}', CUTOFF - 1)
    const check = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('1 written before receipts (not checked)')
  })

  it('checks a release from the cutover against its review receipts', () => {
    const { cache, log } = fixture()
    log.prepare('INSERT INTO sessions VALUES (?, ?, ?)').run('S1', 'hk-1', 1)
    const c = printItem(log, 'S1', 'k1', 7, 'bb'.repeat(32))
    cache.prepare('INSERT INTO ai_batch_review VALUES (?, ?, ?, ?, ?)').run('hand-r', 'company-ai', 'k1', 'released', CUTOFF + 5)
    const missing = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(missing.ok).toBe(false)
    expect(missing.lines.some((line) => line.startsWith('release hand-r'))).toBe(true)
    log.prepare('INSERT INTO review_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?)').run('hand-r', 'release', 'k1', 'S1', 'hk-1', '[7]', JSON.stringify({ 7: c }), CUTOFF + 5)
    const ok = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(ok.ok).toBe(true)
    expect(ok.summary).toContain('1 release(s) from the cutover: 1 with verified review receipts')
  })

  it('reports a missing gateway key as a failure with the command that makes it', () => {
    const { cache, log } = fixture()
    cache.prepare('INSERT INTO ai_batch_items VALUES (?, ?, ?, ?, ?)').run('hand-new', 'company-ai', 'k1', '{}', CUTOFF + 1)
    const check = receiptsCheck({ db: cache, receipts: log, secret: null, cutoffMs: CUTOFF })
    expect(check.ok).toBe(false)
    expect(check.summary).toContain('The gateway key is not on this machine')
    expect(check.fix).toContain('session start')
  })

  it('passes with nothing from the cutover, even with no receipts log yet', () => {
    const { cache } = fixture()
    const check = receiptsCheck({ db: cache, receipts: null, secret: null, cutoffMs: CUTOFF })
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('0 hand answer(s) from the cutover')
  })
})

describe('one local id, two employers', () => {
  it('keeps each employer\'s receipts apart', () => {
    const { cache, log } = fixture()
    log.prepare('INSERT INTO sessions VALUES (?, ?, ?)').run('S1', 'hk-1', 1)
    const a = printItem(log, 'S1', 'k1', 1, 'aa'.repeat(32))
    const b = printItem(log, 'S1', 'k2', 2, 'bb'.repeat(32))
    storeAnswer(cache, log, 'hand-shared', 'k1', 'S1', [1], { 1: a }, CUTOFF + 1)
    storeAnswer(cache, log, 'hand-shared', 'k2', 'S1', [2], { 2: b }, CUTOFF + 2)
    const check = receiptsCheck({ db: cache, receipts: log, secret: SECRET, cutoffMs: CUTOFF })
    expect(check.ok).toBe(true)
    expect(check.summary).toContain('2 with verified receipts')
  })
})

describe('gateway key file', () => {
  it('is read only when it is 32 bytes', () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'jsfg-key-'))
    dirs.push(dir)
    const good = path.join(dir, 'good.key')
    writeFileSync(good, SECRET)
    expect(readGatewaySecret(good)?.length).toBe(32)
    const short = path.join(dir, 'short.key')
    writeFileSync(short, 'short')
    expect(readGatewaySecret(short)).toBeNull()
    expect(readGatewaySecret(path.join(dir, 'missing.key'))).toBeNull()
  })
})
