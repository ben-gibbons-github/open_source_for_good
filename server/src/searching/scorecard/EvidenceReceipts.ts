/**
 * Evidence receipts (the owner, 2026-10-26, "per-item codes"): an answer proves that every item it cites was opened whole. The
 * agents' tool (python/evidence_gateway.py) prints each item with a code, HMAC-SHA256 over the session, the employer key, the item
 * number and the hash of the item's text, keyed by a secret that never leaves the machine's gateway key file
 * (~/.config/jsfg/gateway.key). It logs each printed item in cache/evidence_receipts.sqlite; an answer stores the codes of the
 * items it cites beside it (answer_receipts). This module is the server's side, read only: it verifies the codes against the log
 * and the secret. Production never runs it (DevGuardrails is dev-only).
 *
 *   evidence receipts   every hand answer stored at or after evidence_receipts_cutover_ms has a receipt for each cited item that
 *                       recomputes from the secret and matches an item printed in the answer's session for its key; each release
 *                       from the cutover has the same for its review (review_receipts). Answers before the cutover are counted as
 *                       "written before receipts", not failed.
 *
 * The code function is shared with python/evidence_gateway.py (code_for); the golden test in EvidenceReceipts.test.ts pins both.
 */
import { createHmac, timingSafeEqual } from 'node:crypto'
import { existsSync, readFileSync, statSync } from 'node:fs'
import { homedir } from 'node:os'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'

/** The check's shape (DevGuardrails.GuardrailCheck), restated so this module does not import the guardrails. */
export interface ReceiptCheck {
  name: string
  ok: boolean
  summary: string
  lines: string[]
  fix?: string
}

export const RECEIPTS_CHECK_NAME = 'evidence receipts'
const ALPHABET = 'abcdefghijklmnopqrstuvwxyz234567'
const CODE_CHARS = 6
const EXAMPLES = 20

/** The receipt code of item N printed in SESSION for KEY with text hash SHA: the first six base32 characters of the MAC (30 bits). */
export function receiptCode(secret: Buffer, session: string, key: string, n: number, sha: string): string {
  const mac = createHmac('sha256', secret).update(`${session}|${key}|${n}|${sha}`, 'utf8').digest()
  const bits = mac.readUInt32BE(0) >>> 2
  let out = ''
  for (let i = 0; i < CODE_CHARS; i++) out += ALPHABET[(bits >>> (5 * (5 - i))) & 31]
  return out
}

/** The gateway secret's file: JSFG_GATEWAY_KEY (tests) or ~/.config/jsfg/gateway.key. Null when it is not there. */
export function gatewayKeyFile(): string {
  return process.env.JSFG_GATEWAY_KEY || path.join(homedir(), '.config', 'jsfg', 'gateway.key')
}

/** The receipts log: JSFG_RECEIPTS_DB (tests) or cache/evidence_receipts.sqlite under the server's working directory. */
export function receiptsDbFile(): string {
  return process.env.JSFG_RECEIPTS_DB || path.resolve(process.cwd(), 'cache', 'evidence_receipts.sqlite')
}

export function readGatewaySecret(file: string = gatewayKeyFile()): Buffer | null {
  try {
    if (!existsSync(file) || !statSync(file).isFile()) return null
    const data = readFileSync(file)
    return data.length === 32 ? data : null
  } catch {
    return null
  }
}

export function openReceiptsDb(file: string = receiptsDbFile()): DatabaseSync | null {
  if (!existsSync(file)) return null
  try {
    const db = new DatabaseSync(file, { readOnly: true })
    db.exec('PRAGMA busy_timeout = 60000;')   // the reviewers write it all day: wait for the lock rather than fail the dev start
    return db
  } catch {
    return null
  }
}

/** True when an item N with CODE was printed in SESSION for KEY (its logged text hash recomputes to the code). */
export function openedInSession(db: DatabaseSync, secret: Buffer, session: string, key: string, n: number, code: string): boolean {
  const rows = db.prepare('SELECT text_sha FROM printed_items WHERE session = ? AND key = ? AND item = ?').all(session, key, n) as Array<{ text_sha: string }>
  const want = Buffer.from(code, 'utf8')
  return rows.some((row) => {
    const got = Buffer.from(receiptCode(secret, session, key, n, String(row.text_sha)), 'utf8')
    return got.length === want.length && timingSafeEqual(got, want)
  })
}

export interface ReviewedRow {
  localId: string
  key: string
  /** The answer's time (answers) or its release's time (releases), in ms. */
  atMs: number
}

/** The codes an answer or review stored: the items it needs and its codes ({N: code}). Null when no row is stored. */
interface StoredReceipt { key: string; session: string; cited: number[]; codes: Record<string, string> }

function storedReceipt(db: DatabaseSync, table: 'answer_receipts' | 'review_receipts', localId: string, key: string, kind?: string): StoredReceipt | null {
  // Keyed by the local id AND the employer: a local id (hand-DATE-WHO) is shared by many employers (2026-10-26).
  const row = (kind
    ? db.prepare(`SELECT key, session, required AS cited, codes FROM ${table} WHERE local_id = ? AND key = ? AND kind = ?`).get(localId, key, kind)
    : db.prepare(`SELECT key, session, cited, codes FROM ${table} WHERE local_id = ? AND key = ?`).get(localId, key)) as
    { key: string; session: string; cited: string; codes: string } | undefined
  if (!row) return null
  return { key: String(row.key), session: String(row.session), cited: JSON.parse(String(row.cited)) as number[], codes: JSON.parse(String(row.codes)) as Record<string, string> }
}

/** The problems with one stored receipt: '' when every cited item has a code that verifies for its session and key. */
export function receiptProblem(db: DatabaseSync | null, secret: Buffer | null, stored: StoredReceipt | null, key: string): string {
  if (!stored) return 'no receipts stored'
  if (stored.key !== key) return `receipts were made for ${stored.key}`
  if (!db) return 'the receipts log is missing'
  if (!secret) return 'the gateway key is missing on this machine'
  const missing: number[] = []
  const bad: number[] = []
  for (const n of stored.cited) {
    const code = stored.codes[String(n)]
    if (!code) missing.push(n)
    else if (!openedInSession(db, secret, stored.session, key, n, code)) bad.push(n)
  }
  const parts: string[] = []
  if (missing.length > 0) parts.push(`no code for item ${missing.join(', ')}`)
  if (bad.length > 0) parts.push(`codes for item ${bad.join(', ')} do not match an item printed in session ${stored.session}`)
  return parts.join('; ')
}

interface ReceiptInputs {
  /** The cache database (ai_batch_items, ai_batch_review). */
  db: { prepare(sql: string): { all(...args: unknown[]): unknown[] } }
  /** The receipts log (read only), or null when it is not there. */
  receipts: DatabaseSync | null
  /** The gateway secret, or null when it is not there. */
  secret: Buffer | null
  cutoffMs: number
}

/** The check, over the cache database's hand answers and their releases (see the module comment). */
export function receiptsCheck(input: ReceiptInputs): ReceiptCheck {
  const { db, receipts, secret, cutoffMs } = input
  let answers: ReviewedRow[] = []
  let releases: ReviewedRow[] = []
  try {
    answers = (db.prepare(`SELECT local_id AS localId, key, answered_at_ms AS atMs FROM ai_batch_items
      WHERE task = 'company-ai' AND local_id LIKE 'hand-%' AND answer IS NOT NULL`).all() as unknown as ReviewedRow[])
    releases = (db.prepare(`SELECT local_id AS localId, key, reviewed_at_ms AS atMs FROM ai_batch_review
      WHERE status = 'released' AND local_id LIKE 'hand-%' AND reviewed_at_ms IS NOT NULL`).all() as unknown as ReviewedRow[])
  } catch (error) {
    return { name: RECEIPTS_CHECK_NAME, ok: false, summary: `the cache database could not be read: ${(error as Error).message}`, lines: [], fix: 'check the server database' }
  }
  const beforeAnswers = answers.filter((a) => Number(a.atMs) < cutoffMs).length
  const fromAnswers = answers.filter((a) => Number(a.atMs) >= cutoffMs)
  const fromReleases = releases.filter((r) => Number(r.atMs) >= cutoffMs)
  const failures: string[] = []
  let answersOk = 0
  let releasesOk = 0
  for (const row of fromAnswers) {
    const problem = receiptProblem(receipts, secret, receiptsSafe(receipts, 'answer_receipts', row.localId, row.key), row.key)
    if (problem) failures.push(`answer ${row.localId} (${row.key}): ${problem}`)
    else answersOk++
  }
  for (const row of fromReleases) {
    const problem = receiptProblem(receipts, secret, receiptsSafe(receipts, 'review_receipts', row.localId, row.key, 'release'), row.key)
    if (problem) failures.push(`release ${row.localId} (${row.key}): ${problem}`)
    else releasesOk++
  }
  const counts = `${fromAnswers.length} hand answer(s) from the cutover: ${answersOk} with verified receipts; ${beforeAnswers} written before receipts (not checked); `
    + `${fromReleases.length} release(s) from the cutover: ${releasesOk} with verified review receipts`
  if (secret === null && (fromAnswers.length > 0 || fromReleases.length > 0)) {
    return { name: RECEIPTS_CHECK_NAME, ok: false, summary: `${counts}. The gateway key is not on this machine.`, lines: [],
      fix: 'start a session on this machine once (python3 python/evidence_gateway.py session start --who NAME), then re-run' }
  }
  return {
    name: RECEIPTS_CHECK_NAME,
    ok: failures.length === 0,
    summary: `${counts}.`,
    lines: failures.slice(0, EXAMPLES),
    ...(failures.length > 0 ? {
      fix: 'an answer or release from the cutover without verified receipts: the worker re-adds it with `add --session S` after opening '
        + 'each cited item whole (python3 python/evidence_gateway.py items KEY N --session S), or the reviewer releases it again with '
        + '`release --session S` and a note carrying the codes; answers written before receipts are not checked',
    } : {}),
  }
}

/** The stored receipt of one id, or null (a missing table counts as none). */
function receiptsSafe(receipts: DatabaseSync | null, table: 'answer_receipts' | 'review_receipts', localId: string, key: string, kind?: string): StoredReceipt | null {
  if (!receipts) return null
  try {
    return storedReceipt(receipts, table, localId, key, kind)
  } catch {
    return null
  }
}
