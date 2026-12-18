/**
 * Checker holds (the owner, 2026-10-26: "the double checking agents should be able to put a hold in the database on an employer
 * level; if any employer is held this way the dev server won't start until it's fixed"). A checker who finds a wrong claim places
 * a hold (python/checker_holds.py hold); it is open until a reviewer has released a fix and clears it (checker_holds.py clear,
 * which checks the receipts). The holds are rows of the checker_holds table in the cache database (ai_batch's; the table is
 * created with the review table, so a database without it has no holds).
 *
 *   checker holds   no hold is open (cleared_at_ms NULL) for any employer. Read only; the dev server stops while one is open.
 */
import type { VersionsDb } from './ScoringVersions.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

/** The check's shape (DevGuardrails.GuardrailCheck), restated so this module does not import the guardrails. */
export interface HoldCheck {
  name: string
  ok: boolean
  summary: string
  lines: string[]
  fix?: string
}

export const CHECKER_HOLDS_CHECK_NAME = 'checker holds'
export const CHECKER_HOLDS_FIX = 'a reviewer fixes and releases the answer, then python3 python/checker_holds.py clear KEY --hold ID --by NAME --note "what was fixed" --session S'
const EXAMPLES = 20

export interface OpenHold {
  id: number
  key: string
  employerName: string
  heldBy: string
  reason: string
  heldAtMs: number
}

/** The open holds (cleared_at_ms NULL), oldest first. A database without the table has none. */
export function openCheckerHolds(db: VersionsDb): OpenHold[] {
  let rows: Array<Record<string, unknown>>
  try {
    rows = db.prepare(`SELECT id, key, employer_name AS employerName, held_by AS heldBy, reason, held_at_ms AS heldAtMs
      FROM checker_holds WHERE cleared_at_ms IS NULL ORDER BY held_at_ms, id`).all() as unknown as Array<Record<string, unknown>>
  } catch (error) {
    if (/no such table/i.test((error as Error).message)) return []
    throw error
  }
  return rows.map((row) => ({ id: Number(row.id), key: String(row.key), employerName: String(row.employerName),
    heldBy: String(row.heldBy), reason: String(row.reason), heldAtMs: Number(row.heldAtMs) }))
}

function since(ms: number): string {
  return new Date(ms).toISOString().slice(0, 16).replace('T', ' ') + ' UTC'
}

export function checkerHoldsCheck(db: VersionsDb): HoldCheck {
  let open: OpenHold[]
  try {
    // A hold on an employer the server does not load (another pipeline version, UnloadedEmployers.ts) does not stop it: the employer is as if never scored.
    const left = unloadedEmployerKeys()
    open = openCheckerHolds(db).filter((hold) => !left.has(hold.key))
  } catch (error) {
    return { name: CHECKER_HOLDS_CHECK_NAME, ok: false, summary: `the checker holds could not be read: ${(error as Error).message}`,
      lines: [], fix: 'check the cache database (checker_holds, python/checker_holds.py list)' }
  }
  const employers = new Set(open.map((hold) => hold.key)).size
  const lines = open.slice(0, EXAMPLES).map((hold) =>
    `#${hold.id} ${hold.key} (${hold.employerName}): held by ${hold.heldBy} since ${since(hold.heldAtMs)}: ${hold.reason.replace(/\s+/g, ' ').slice(0, 200)}`)
  if (open.length > EXAMPLES) lines.push(`... and ${open.length - EXAMPLES} more (python3 python/checker_holds.py list --open)`)
  return {
    name: CHECKER_HOLDS_CHECK_NAME,
    ok: open.length === 0,
    summary: open.length === 0 ? 'no checker hold is open.' : `${open.length} open checker hold(s) on ${employers} employer(s).`,
    lines,
    ...(open.length > 0 ? { fix: CHECKER_HOLDS_FIX } : {}),
  }
}
