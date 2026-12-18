/**
 * The agreement guardrail (the owner, 2026-10-26: "the dev server doesn't start until there's at least 0.85 agreement on evidence
 * score vs vibe score. This must be on a global basis & per employer type"). Dev only; in the start-up order it comes LAST, and
 * it is measured only once every earlier check passes (the coordinator's ruling, 2026-10-26: "put this new assert last ... before
 * we check if it hits 0.85"). Until then it reports WAITING, lists the earlier checks still failing, prints the current figures
 * marked "for information", and still blocks the start.
 *
 * The pairing is agreement.py's (python/experiments/tools/agreement.py, vibe_tracking.fresh_frame):
 *   - each employer with a stored evidence scorecard (scraped_employer_cache.scorecard_json; its scores.overall is the
 *     user-facing evidence overall score the site shows),
 *   - paired with its averaged blind reader grade overall in the dev export (cache/dev_reader_grades.json), only when the grade
 *     was made from readings of the answer the employer has now (every basis but 'earlier': an older answer's grade is left out,
 *     as fresh_frame leaves it out),
 *   - employers the export lists as excluded (Anthropic) are left out,
 *   - grouped by organisation type (the stored answer's impact.organisation_type, merged with the hand answers).
 * Spearman rank correlation with average ranks for ties (pandas' corr(method='spearman')).
 *
 * The global value must reach the 'agreement' global threshold; every type with at least 'agreement_min_n' graded employers
 * must reach its own 'agreement' row, else the global one. Smaller types are listed as "not measured" (not failing). Thresholds
 * are in the server's database (GuardrailThresholds.ts). The four categories are reported for information; only overall gates.
 *
 * The gate reads the HIDDEN half only (the owner, 2026-10-27, item 4): the md5 split agreement.py calls 'hidden' (halfOf below:
 * md5('fresh' + key), an even value is 'shown'), the half no fit has read. The shown half is printed for information only.
 */
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import type { DatabaseSync } from 'node:sqlite'
import { AGREEMENT_CHECK, AGREEMENT_MIN_N_CHECK, GLOBAL_SCOPE, threshold } from './GuardrailThresholds.js'
import type { GuardrailCheck } from './DevGuardrails.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

export const AGREEMENT_CATEGORIES = ['overall', 'impact', 'org', 'qol'] as const
type Category = (typeof AGREEMENT_CATEGORIES)[number]

export interface AgreementPair {
  key: string
  type: string
  /** The stored evidence scores (the site's user-facing numbers): overall, impact, org (audit), qol. */
  scores: Record<Category, number>
  /** The averaged blind reader grades of the export. */
  grades: Record<Category, number>
}

export interface GradesExport {
  version?: number
  excluded?: Record<string, string>
  grades?: Record<string, { overall: number; impact: number; org: number; qol: number; readings?: number; basis?: string }>
}

/** Average ranks (ties share the mean of their positions), as pandas ranks them. */
export function ranks(values: number[]): number[] {
  const order = values.map((v, i) => [v, i] as const).sort((a, b) => a[0] - b[0])
  const out = new Array<number>(values.length)
  let i = 0
  while (i < order.length) {
    let j = i
    while (j + 1 < order.length && order[j + 1][0] === order[i][0]) j += 1
    const mean = (i + j) / 2 + 1
    for (let k = i; k <= j; k += 1) out[order[k][1]] = mean
    i = j + 1
  }
  return out
}

function pearson(x: number[], y: number[]): number {
  const n = x.length
  const mx = x.reduce((a, b) => a + b, 0) / n
  const my = y.reduce((a, b) => a + b, 0) / n
  let sxy = 0
  let sxx = 0
  let syy = 0
  for (let i = 0; i < n; i += 1) {
    sxy += (x[i] - mx) * (y[i] - my)
    sxx += (x[i] - mx) ** 2
    syy += (y[i] - my) ** 2
  }
  return sxy / Math.sqrt(sxx * syy)
}

/** Spearman rank correlation. NaN when fewer than two pairs or one side is constant (no ranking to agree with). */
export function spearman(x: number[], y: number[]): number {
  if (x.length !== y.length || x.length < 2) return Number.NaN
  return pearson(ranks(x), ranks(y))
}

const levelOf = (value: unknown): unknown => (value && typeof value === 'object' && !Array.isArray(value) ? (value as { level?: unknown }).level : value)

/** The graded pairs: the stored evidence scores against the export's fresh grades, excluded employers left out. */
export function agreementPairs(db: DatabaseSync, grades: GradesExport, typeOf: (key: string) => string | undefined): AgreementPair[] {
  const excluded = new Set(Object.keys(grades.excluded ?? {}))
  const stored = new Map<string, Record<Category, number>>()
  const left = unloadedEmployerKeys()   // not loaded: another pipeline version (UnloadedEmployers.ts)
  for (const row of (db.prepare("SELECT employer_key AS key, json_extract(scorecard_json, '$.scores') AS scores FROM scraped_employer_cache WHERE scorecard_json != ''").all() as Array<{ key: string; scores: string | null }>).filter((r) => !left.has(r.key))) {
    let s: Record<string, unknown> = {}
    try {
      s = (JSON.parse(String(row.scores ?? '{}')) as Record<string, unknown> | null) ?? {}
    } catch {
      continue
    }
    if (typeof s.overall !== 'number') continue
    stored.set(row.key, { overall: s.overall, impact: Number(s.impact), org: Number(s.audit), qol: Number(s.qualityOfLife) })
  }
  const out: AgreementPair[] = []
  for (const [key, g] of Object.entries(grades.grades ?? {})) {
    if (excluded.has(key) || g.basis === 'earlier') continue   // 'earlier': a grade of an answer the employer no longer has
    const s = stored.get(key)
    if (!s) continue
    out.push({
      key,
      type: typeOf(key) || 'unknown',
      scores: s,
      grades: { overall: g.overall, impact: g.impact, org: g.org, qol: g.qol },
    })
  }
  return out
}

/** Spearman of one category over a set of pairs. */
function rho(pairs: AgreementPair[], category: Category): number {
  return spearman(pairs.map((p) => p.scores[category]), pairs.map((p) => p.grades[category]))
}

const f2 = (n: number) => (Number.isFinite(n) ? n.toFixed(3) : 'n/a')

export interface AgreementRow { type: string; n: number; rho: Record<Category, number>; threshold: number | null; ok: boolean | null }

/** The table: the global row first, then each type with at least min_n pairs (largest first), then the types under it. */
export function agreementRows(pairs: AgreementPair[], minN: number, thresholdFor: (type: string) => number): { global: AgreementRow; types: AgreementRow[]; unmeasured: Array<{ type: string; n: number }> } {
  const globalRow: AgreementRow = { type: 'ALL', n: pairs.length, rho: Object.fromEntries(AGREEMENT_CATEGORIES.map((c) => [c, rho(pairs, c)])) as Record<Category, number>, threshold: thresholdFor(GLOBAL_SCOPE), ok: null }
  const byType = new Map<string, AgreementPair[]>()
  for (const p of pairs) byType.set(p.type, [...(byType.get(p.type) ?? []), p])
  const types: AgreementRow[] = []
  const unmeasured: Array<{ type: string; n: number }> = []
  for (const [type, list] of [...byType.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))) {
    if (list.length < minN) {
      unmeasured.push({ type, n: list.length })
      continue
    }
    const t = thresholdFor(type)
    const r = rho(list, 'overall')
    types.push({ type, n: list.length, rho: Object.fromEntries(AGREEMENT_CATEGORIES.map((c) => [c, rho(list, c)])) as Record<Category, number>, threshold: t, ok: r >= t })
  }
  globalRow.ok = globalRow.rho.overall >= (globalRow.threshold ?? Number.POSITIVE_INFINITY)
  return { global: globalRow, types, unmeasured }
}

export const AGREEMENT_FIX = 'raise the agreement (python3 python/experiments/tools/agreement.py --cached names the types and the ones under 0.85; the vibe side is howToVibeGrade.md), or, for one organisation type only, set a lower value with a reason AND the owner\'s sign-off line in agent/owner_signoffs.txt: npm run scoring-versions -- threshold set agreement TYPE VALUE --reason "..." (the server reads it at its next start)'

/** The md5 split of agreement.py (hand_half and vibe_splits): 'shown' when md5('fresh' + key), read as an integer, is even, else 'hidden'.
 * An integer's parity is its last hex digit's, so the last digit decides. */
export function halfOf(key: string): 'shown' | 'hidden' {
  const last = createHash('md5').update(`fresh${key}`, 'utf8').digest('hex').slice(-1)
  return parseInt(last, 16) % 2 === 0 ? 'shown' : 'hidden'
}

/** The guardrail: waits until every earlier check passes (the owner's order), then gates the global and per-type overall rho. */
export function agreementCheck(db: DatabaseSync, earlier: GuardrailCheck[], grades: GradesExport | null, typeOf: (key: string) => string | undefined): GuardrailCheck {
  const name = 'agreement'
  if (!grades || grades.version !== 2 || !grades.grades) {
    return { name, ok: false, summary: 'WAITING: the dev export of the blind reader grades is missing or old: nothing to measure yet.', lines: [], fix: 'from a Claude session: python3 python/vibe/vibe_db.py export-dev' }
  }
  const all = agreementPairs(db, grades, typeOf)
  const pairs = all.filter((p) => halfOf(p.key) === 'hidden')   // the gate: the half no fit has read
  const shown = all.filter((p) => halfOf(p.key) === 'shown')
  const minN = threshold(AGREEMENT_MIN_N_CHECK)
  const table = agreementRows(pairs, minN, (type) => threshold(AGREEMENT_CHECK, type === 'ALL' ? GLOBAL_SCOPE : type))
  const shownGlobal = agreementRows(shown, minN, () => 0).global
  const infoLines = [
    `measured on the hidden half (the half no fit has read): ALL ${table.global.n} graded employers, overall ${f2(table.global.rho.overall)} (impact ${f2(table.global.rho.impact)}, org ${f2(table.global.rho.org)}, qol ${f2(table.global.rho.qol)})`,
    `for information, the shown half (${shown.length} employers, fits may read it): overall ${f2(shownGlobal.rho.overall)}`,
    ...table.types.map((r) => `  ${r.type} ${r.n}: overall ${f2(r.rho.overall)} (threshold ${r.threshold}) impact ${f2(r.rho.impact)} org ${f2(r.rho.org)} qol ${f2(r.rho.qol)}`),
  ]
  const unmeasuredLine = table.unmeasured.length > 0 ? `not measured (under ${minN} graded employers): ${table.unmeasured.map((u) => `${u.type} ${u.n}`).join(', ')}` : ''
  const waitingOn = earlier.filter((c) => !c.ok).map((c) => c.name)
  if (waitingOn.length > 0) {
    return {
      name, ok: false,
      summary: `WAITING: not measured until the employer data is complete and the medal re-balance is recorded (owner, 2026-10-26). Still failing before it: ${waitingOn.join(', ')}.`,
      lines: [...infoLines, ...(unmeasuredLine ? [unmeasuredLine] : [])],
      fix: 'make the earlier checks pass (the lines above name them and their fixes), then this one is measured',
    }
  }
  const failingTypes = table.types.filter((r) => r.ok === false)
  const globalOk = table.global.ok === true
  const ok = globalOk && failingTypes.length === 0
  const lines = [...infoLines, ...(unmeasuredLine ? [unmeasuredLine] : [])]
  if (!globalOk) lines.push(`global overall ${f2(table.global.rho.overall)} is below ${table.global.threshold}`)
  for (const r of failingTypes) lines.push(`type ${r.type} (${r.n}): overall ${f2(r.rho.overall)} is below its threshold ${r.threshold}`)
  return {
    name, ok,
    summary: ok
      ? `overall agreement ${f2(table.global.rho.overall)} globally (threshold ${table.global.threshold}) and in all ${table.types.length} measured types (${pairs.length} graded employers).`
      : `overall agreement ${f2(table.global.rho.overall)} globally (threshold ${table.global.threshold}); ${failingTypes.length} of ${table.types.length} measured types below their thresholds.`,
    lines,
    ...(ok ? {} : { fix: AGREEMENT_FIX }),
  }
}

/** The export read from its file (null when missing or unreadable). */
export function readGradesExport(file: string): GradesExport | null {
  try {
    return existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as GradesExport) : null
  } catch {
    return null
  }
}

/** The stored answer's organisation type, merged with the hand answers as the scorer reads it (StoredAnswer.answers). */
export function typeFromAnswers(answers: Record<string, any>): string {
  const value = levelOf(answers?.impact?.organisation_type)
  return typeof value === 'string' ? value : ''
}
