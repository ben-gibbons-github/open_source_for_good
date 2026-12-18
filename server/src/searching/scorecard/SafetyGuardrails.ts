/**
 * The owner's guardrails, batch 2 (2026-10-25: "Add as many server stopping asserts as you can"): data safety and process.
 * Registered in DevGuardrails.guardrailReport (the dev start's exit 1 and `npm run scoring-versions -- report`); the three that
 * decide what visitors see also stop the PRODUCTION start (index.ts, refuseLaunchOnSafetyFailure). guardrails.md ("Batch 2")
 * is the whole design, with the fix for each.
 *
 *   10 renames resolve    employer-renames.txt has no chain (A -> B where B is itself renamed), no cycle, no conflicting twin
 *                         lines, no malformed line, and every target is a valid new name (production too)
 *   12 hide rules         the rules that hide an employer (RedFlagHiding.ts) are the ones locked in data/hide_rules_lock.json,
 *                         which `python3 python/guardrails_check.py lock-hide-rules` writes only once `ai_batch.py unhidden` is
 *                         empty (production too)
 *   17 clean image        the Docker build context can't include python/vibe, python/search_db or the dev exports; the running
 *                         production image holds none of them (production too)
 *   python checks         6 ledgers append-only, 7 uncommitted data, 8 backups, 9 one worker per key, 11 held queue, 12 unhidden,
 *                         13 writer models, 14 vibe isolation, 15 search records, 16 budget: python/guardrails_check.py writes
 *                         cache/guardrails_check.json; a missing, stale (over 12 hours) or failing file stops the dev start
 *
 * Server-side checks read only server-side data (the renames file, the stored scorecards, the lock, the image's files); the
 * Python-side ones read ledgers, git, backups and the queue, which the server never may.
 */
import { createHash } from 'node:crypto'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { EMPLOYER_RENAMES_FILE, employerNameKey, renameFields } from '../../scraping/core/EmployerRenames.js'
import type { GuardrailCheck, StoredAnswer } from './DevGuardrails.js'
import { pythonCheckMaxAgeHours, threshold } from './GuardrailThresholds.js'
import { DEFAULT_LIVE_OVERALL_FLOOR, DEFAULT_LIVE_SCORE_FLOOR, DEFAULT_LIVE_SCORE_FLOOR_ANY, RED_FLAG_RULES, SIZED, SIZED_RULES, redFlagReasons } from './RedFlagHiding.js'
import type { ScorecardAnswers } from './CompanyScorecard.js'
import { hidingCheck } from './HidingGuardrail.js'

const EXAMPLES = 20
const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const isProduction = () => process.env.NODE_ENV === 'production'
const topExamples = (items: string[], n = EXAMPLES) => (items.length > n ? `${items.slice(0, n).join('; ')}; ... (${items.length})` : items.join('; '))

// ── 10: renames resolve ─────────────────────────────────────────────────────────────────────────────────────────────────
export interface RenameLine { line: number; source: string; name: string; newName: string; prefix: string }

/** A new name an ad can carry: 2 to 120 characters, no bare separator, link, e-mail address, control or zero-width character, not just digits. */
export function validNewName(name: string): boolean {
  // A spaced bar ("The United Firm | La Liga Defensora", a board's site title) and an "@" ("@one Alliance") are names; a bare bar splits the line and an e-mail address is not an employer.
  return name.length >= threshold('employer_name_min_chars') && name.length <= threshold('employer_name_max_chars') && name === name.trim() && !/(?<!\s)\||\|(?!\s)/.test(name) && !/:\/\/|\S@\S+\.\S/.test(name)
    && !/[\u0000-\u001f\u200b-\u200f\ufeff]/.test(name) && !/^[\d\s.,-]+$/.test(name)
}

export function renameLines(text: string): { lines: RenameLine[]; malformed: string[] } {
  const lines: RenameLine[] = []
  const malformed: string[] = []
  text.split('\n').forEach((raw, i) => {
    const line = raw.replace(/\s+#.*$/, '').trim()
    if (!line || line.startsWith('#')) return
    const fields = renameFields(line)
    if (fields.length < 3 || fields.length > 4 || fields.slice(0, 3).some((f) => !f)) {
      malformed.push(`line ${i + 1}: ${fields.length} fields (${line.slice(0, 60)})`)
      return
    }
    lines.push({ line: i + 1, source: fields[0], name: fields[1], newName: fields[2], prefix: fields[3] ?? '' })
  })
  return { lines, malformed }
}

export function renamesResolveCheck(text: string, existing?: ReadonlySet<string>): GuardrailCheck {
  const { lines, malformed } = renameLines(text)
  const problems: string[] = malformed.map((m) => `malformed ${m}`)
  const edges = new Map<string, Map<string, RenameLine>>()   // source -> name key -> its line (a prefix-less or first one)
  const seen = new Map<string, RenameLine>()
  let invalid = 0
  let exists = 0
  for (const l of lines) {
    const from = employerNameKey(l.name)
    const to = employerNameKey(l.newName)
    if (!validNewName(l.newName)) {
      invalid++
      problems.push(`line ${l.line}: ${l.source}|${l.name} -> "${l.newName}" is not a valid new name`)
    }
    if (l.prefix && !/^https?:\/\//.test(l.prefix)) problems.push(`line ${l.line}: the address prefix "${l.prefix.slice(0, 40)}" is not a link, so the line matches no ad and strands them`)
    const dupKey = `${l.source}|${from}|${l.prefix}`
    const twin = seen.get(dupKey)
    if (twin && employerNameKey(twin.newName) !== to) problems.push(`line ${l.line}: ${l.source}|${l.name} is also renamed on line ${twin.line} to a different name ("${twin.newName}" and "${l.newName}"): only the last counts, the first strands its ads`)
    seen.set(dupKey, l)
    if (from === to) continue   // a capitals-only fix
    const bySource = edges.get(l.source) ?? new Map<string, RenameLine>()
    if (!bySource.has(from) || !l.prefix) bySource.set(from, l)
    edges.set(l.source, bySource)
    if (existing?.has(to)) exists++
  }
  let chains = 0
  let cycles = 0
  for (const [source, bySource] of edges) {
    for (const [from, l] of bySource) {
      const to = employerNameKey(l.newName)
      const next = bySource.get(to)
      if (!next) continue
      // follow the chain to its end or back to a name already visited
      const visited = new Set([from])
      let at = to
      let cyclic = false
      for (let step = 0; step < 50; step++) {
        if (visited.has(at)) { cyclic = true; break }
        visited.add(at)
        const hop = bySource.get(at)
        if (!hop) break
        at = employerNameKey(hop.newName)
      }
      if (cyclic) {
        cycles++
        problems.push(`line ${l.line}: ${source}|${l.name} -> ${l.newName} is part of a cycle`)
      } else {
        chains++
        problems.push(`line ${l.line}: ${source}|${l.name} -> ${l.newName}, but "${l.newName}" is itself renamed (line ${next.line}, to "${next.newName}"): ads are renamed twice and the first target is stranded`)
      }
    }
  }
  return {
    name: 'renames resolve',
    ok: problems.length === 0,
    summary: `${lines.length} rename lines: ${chains} chains, ${cycles} cycles, ${invalid} invalid new names, ${malformed.length} malformed; ${problems.length} problems.`
      + (existing ? ` ${exists} lines' targets are employers with a stored scorecard.` : ''),
    lines: problems.slice(0, EXAMPLES).map((p) => `FAIL ${p}`),
    ...(problems.length > 0 ? { fix: 'edit server/data/employer-renames.txt: point the first line straight at the last name, delete a cycle, fix the target (Source|Name|New name[|Address prefix]); python/name_clashes.py writes detected lines after its marker' } : {}),
  }
}

export function renamesCheck(file = EMPLOYER_RENAMES_FILE, existing?: ReadonlySet<string>): GuardrailCheck {
  try {
    return renamesResolveCheck(existsSync(file) ? readFileSync(file, 'utf8') : '', existing)
  } catch (error) {
    return { name: 'renames resolve', ok: false, summary: `the renames file could not be read: ${String(error)}`, lines: [], fix: 'server/data/employer-renames.txt' }
  }
}

// ── 12: hide rules ──────────────────────────────────────────────────────────────────────────────────────────────────────
const HIDE_LOCK_FILES = [path.resolve(moduleDir, '../../../data/hide_rules_lock.json'), path.resolve(moduleDir, '../../data/hide_rules_lock.json')]
let hideLockOverride: string | null | undefined
/** For tests: this lock file (or none: null) in place of data/hide_rules_lock.json (undefined: the default again). */
export function setHideLockFileForTesting(file: string | null | undefined): void {
  hideLockOverride = file
}

/** The rules that hide an employer, canonical: python/guardrails_check.hide_fingerprint builds the same JSON from live_site.py
 * (allegation_gravity is left out: it is set by the claim checks, so Python's table has no row for it). */
export function hideRulesText(): string {
  const rules = RED_FLAG_RULES.filter(([, key]) => key !== 'allegation_gravity')
    .map(([part, key, levels]) => [part, key, [...levels].sort()] as [string, string, string[]])
    .sort((a, b) => { const x = `${a[0]}\u0000${a[1]}`; const y = `${b[0]}\u0000${b[1]}`; return x < y ? -1 : x > y ? 1 : 0 })
  return JSON.stringify({ floors: [DEFAULT_LIVE_SCORE_FLOOR, DEFAULT_LIVE_SCORE_FLOOR_ANY, DEFAULT_LIVE_OVERALL_FLOOR], rules, sized: [...SIZED].sort(), sizedRules: [...SIZED_RULES].sort() })
}

export function hideRulesFingerprint(): string {
  return createHash('sha256').update(hideRulesText()).digest('hex')
}

export function hideRulesCheck(stored?: readonly StoredAnswer[], lockFile?: string | null): GuardrailCheck {
  const file = lockFile === undefined ? (hideLockOverride === undefined ? HIDE_LOCK_FILES.find((f) => existsSync(f)) : hideLockOverride ?? undefined) : lockFile ?? undefined
  const fingerprint = hideRulesFingerprint()
  let locked = ''
  try {
    locked = file && existsSync(file) ? String((JSON.parse(readFileSync(file, 'utf8')) as { fingerprint?: string }).fingerprint ?? '') : ''
  } catch {
    locked = ''
  }
  const lines: string[] = []
  const problems: string[] = []
  if (!locked) problems.push('no hide-rules lock (data/hide_rules_lock.json) or it is unreadable')
  else if (locked !== fingerprint) problems.push(`the hide rules in RedFlagHiding.ts (${fingerprint.slice(0, 12)}) are not the locked ones (${locked.slice(0, 12)}): the rules changed since \`ai_batch.py unhidden\` was last read to empty`)
  let hidden = 0
  if (stored) {
    const byLabel = new Map<string, number>()
    for (const s of stored) {
      const reasons = redFlagReasons(s.answers as unknown as ScorecardAnswers)
      if (reasons.length === 0) continue
      hidden++
      for (const r of reasons) {
        if (!r.trim()) problems.push(`${s.key}: hidden for an empty reason`)
        const label = r.split(':')[0]
        byLabel.set(label, (byLabel.get(label) ?? 0) + 1)
      }
    }
    lines.push(`${hidden} of ${stored.length} stored scorecards are hidden by a red-flag rule: ${[...byLabel.entries()].sort((a, b) => b[1] - a[1]).map(([l, n]) => `${l} ${n}`).join(', ') || 'none'}`)
  }
  return {
    name: 'hide rules',
    ok: problems.length === 0,
    summary: `hide rules fingerprint ${fingerprint.slice(0, 12)}, ${locked ? `locked ${locked.slice(0, 12)}` : 'not locked'}${stored ? `; ${hidden} hidden` : ''}.`,
    lines: [...lines, ...problems.map((p) => `FAIL ${p}`)],
    ...(problems.length > 0 ? { fix: 'python3 python/ai_batch.py unhidden: reopen and read each answer in full, release; then python3 python/guardrails_check.py lock-hide-rules (CLAUDE.md)' } : {}),
  }
}

// ── 17: clean image ─────────────────────────────────────────────────────────────────────────────────────────────────────
/** Docker's .dockerignore semantics: patterns in order, the last match wins, `!` re-includes; `**` spans folders, `*` does not;
 * a pattern that matches a folder matches everything in it. */
export function dockerignoreMatches(patterns: readonly string[], rel: string): boolean {
  const toRegex = (pattern: string): RegExp => {
    const p = pattern.replace(/^\/+/, '').replace(/\/+$/, '')
    let out = ''
    for (let i = 0; i < p.length;) {
      if (p.startsWith('**/', i)) { out += '(?:.*/)?'; i += 3 }
      else if (p.startsWith('**', i)) { out += '.*'; i += 2 }
      else if (p[i] === '*') { out += '[^/]*'; i += 1 }
      else if (p[i] === '?') { out += '[^/]'; i += 1 }
      else { out += p[i].replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); i += 1 }
    }
    return new RegExp(`^${out}(?:/.*)?$`)
  }
  let ignored = false
  for (const raw of patterns) {
    const line = raw.trim()
    if (!line || line.startsWith('#')) continue
    const negate = line.startsWith('!')
    if (toRegex(negate ? line.slice(1) : line).test(rel)) ignored = !negate
  }
  return ignored
}

/** Paths that must never be in the build context (so never in the image). */
export const NEVER_IN_IMAGE = [
  'python/vibe/ranks.sqlite', 'python/vibe/grades.jsonl', 'python/vibe/vibe_grades.sqlite', 'python/vibe/vibe_db.py', 'python/search_db/searches.sqlite',
  'python/search_db/search_db.py', 'server/cache/dev_reader_grades.json', 'server/cache/dev_rank_order.json', 'server/cache/dev_anything.json',
  'server/cache/guardrails_check.json', 'server/cache/scraped_jobs.sqlite', 'server/cache/ai_batch.sqlite',
]

export function imageContextProblems(dockerfile: string, dockerignore: string): string[] {
  const patterns = dockerignore.split('\n')
  const problems = NEVER_IN_IMAGE.filter((p) => !dockerignoreMatches(patterns, p)).map((p) => `${p} is not ignored by .dockerignore: the Docker build context would include it`)
  for (const line of dockerfile.split('\n')) {
    const parts = line.trim().split(/\s+/)
    if (!['COPY', 'ADD'].includes(parts[0]) || parts.some((x) => x.startsWith('--from='))) continue
    for (const source of parts.slice(1, -1).filter((x) => !x.startsWith('--'))) {
      if (source === '.' || source === './' || source.startsWith('python') || source.startsWith('./python') || source === '*') problems.push(`the Dockerfile copies "${source}": only server/ and client/ may be copied`)
    }
  }
  return problems
}

/** Files the running production image must not hold (from the server's working directory, /app/server). */
export function imageFilesPresent(serverDir = process.cwd()): string[] {
  const found: string[] = []
  const root = path.resolve(serverDir, '..')
  for (const rel of ['python/vibe', 'python/search_db', 'python']) {
    if (existsSync(path.join(root, rel))) found.push(rel)
  }
  const cache = path.join(serverDir, 'cache')
  if (existsSync(cache)) {
    for (const f of readdirSync(cache)) if (/^dev_.*\.json$/.test(f) || f === 'guardrails_check.json') found.push(`server/cache/${f}`)
  }
  return found
}

export function cleanImageCheck(options: { repoRoot?: string; serverDir?: string; production?: boolean } = {}): GuardrailCheck {
  const repoRoot = options.repoRoot ?? path.resolve(moduleDir, '../../../..')
  const problems: string[] = []
  const lines: string[] = []
  const dockerfile = path.join(repoRoot, 'Dockerfile')
  if (existsSync(dockerfile)) {
    const ignoreFile = path.join(repoRoot, '.dockerignore')
    problems.push(...imageContextProblems(readFileSync(dockerfile, 'utf8'), existsSync(ignoreFile) ? readFileSync(ignoreFile, 'utf8') : ''))
    lines.push(`the build context (Dockerfile + .dockerignore) keeps ${NEVER_IN_IMAGE.length} dev-only paths out`)
  } else {
    lines.push('no Dockerfile here (this is the running image): its files are checked instead')
  }
  if (options.production ?? isProduction()) problems.push(...imageFilesPresent(options.serverDir).map((f) => `${f} is in the running production image`))
  return {
    name: 'clean image',
    ok: problems.length === 0,
    summary: `the production image carries no python/vibe, python/search_db or dev export: ${problems.length} leaks.`,
    lines: [...lines, ...problems.map((p) => `FAIL ${p}`)],
    ...(problems.length > 0 ? { fix: 'add the path to .dockerignore (python/vibe/, python/search_db/, server/cache/*) and never COPY python/ in the Dockerfile; rebuild the image' } : {}),
  }
}

// ── the Python checks' result file ──────────────────────────────────────────────────────────────────────────────────────
const PYTHON_FIX = 'python3 python/guardrails_check.py (writes server/cache/guardrails_check.json); each failing check prints its own fix'

export function pythonChecks(file = path.resolve(process.cwd(), 'cache', 'guardrails_check.json'), now = Date.now()): GuardrailCheck[] {
  let data: { writtenAt?: string; checks?: Array<{ key?: string; name?: string; ok?: boolean; summary?: string; lines?: string[]; fix?: string }> }
  try {
    data = JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    return [{ name: 'python checks', ok: false, summary: `${path.basename(file)} is missing or unreadable: the ledger, backup, queue, budget and isolation checks have not run.`, lines: [], fix: PYTHON_FIX }]
  }
  const age = now - Date.parse(String(data.writtenAt ?? ''))
  const checks = Array.isArray(data.checks) ? data.checks : []
  const maxHours = pythonCheckMaxAgeHours()
  if (!Number.isFinite(age) || age > maxHours * 3_600_000) {
    return [{ name: 'python checks', ok: false, summary: `${path.basename(file)} was written ${Number.isFinite(age) ? `${(age / 3_600_000).toFixed(1)} hours ago` : 'at an unknown time'} (over ${maxHours} hours): run the checks again.`, lines: [], fix: PYTHON_FIX }]
  }
  if (checks.length === 0) return [{ name: 'python checks', ok: false, summary: `${path.basename(file)} holds no checks.`, lines: [], fix: PYTHON_FIX }]
  return checks.map((c) => ({
    name: String(c.name ?? c.key ?? 'python check'),
    ok: c.ok === true,
    summary: `${String(c.summary ?? '')} (python, ${data.writtenAt})`,
    lines: Array.isArray(c.lines) ? c.lines.map(String) : [],
    ...(c.ok === true ? {} : { fix: String(c.fix ?? PYTHON_FIX) }),
  }))
}

// ── registered in DevGuardrails.guardrailReport ─────────────────────────────────────────────────────────────────────────
let safetyOverride: GuardrailCheck[] | undefined
/** For tests: these checks in place of the real ones (undefined: the real ones again). */
export function setSafetyChecksForTesting(checks: GuardrailCheck[] | undefined): void {
  safetyOverride = checks
}

export function safetyChecks(stored: readonly StoredAnswer[], options: { pythonFile?: string; now?: number } = {}): GuardrailCheck[] {
  if (safetyOverride) return safetyOverride
  const existing = new Set(stored.map((s) => s.key))
  return [renamesCheck(EMPLOYER_RENAMES_FILE, existing), hideRulesCheck(stored), cleanImageCheck(), ...pythonChecks(options.pythonFile, options.now)]
}

export { topExamples as safetyExamples }

/** index.ts, before the server listens: on the release server the three checks that decide what visitors see (10, 12, 17); a
 * failure prints the report and exits 1. Dev runs them in guardrailReport instead. */
export function refuseLaunchOnSafetyFailure(exit: (code: number) => never | void = (code) => process.exit(code), options: { production?: boolean; renamesFile?: string; lockFile?: string | null; repoRoot?: string; serverDir?: string; hiding?: boolean } = {}): GuardrailCheck[] | null {
  if (!(options.production ?? isProduction())) return null
  const checks = [renamesCheck(options.renamesFile), hideRulesCheck(undefined, options.lockFile), cleanImageCheck({ repoRoot: options.repoRoot, serverDir: options.serverDir, production: true }),
    // 2026-10-29 (the owner): every employer the hide rules hide is hidden by the live site's code (HidingGuardrail.ts)
    ...(options.hiding === false ? [] : [hidingCheck()])]
  const failed = checks.filter((c) => !c.ok)
  if (failed.length === 0) {
    console.log(`[Guardrails] release gate: renames resolve, hide rules locked, image clean, hiding enforced.`)
    return checks
  }
  for (const c of failed) {
    console.error(`[Guardrails] FAIL ${c.name}: ${c.summary}`)
    for (const line of c.lines) console.error(`    ${line}`)
    if (c.fix) console.error(`    to fix: ${c.fix}`)
  }
  console.error('[Guardrails] The release server does not launch (the owner, 2026-10-25: server-stopping asserts; guardrails.md, Batch 2).')
  exit(1)
  return checks
}
