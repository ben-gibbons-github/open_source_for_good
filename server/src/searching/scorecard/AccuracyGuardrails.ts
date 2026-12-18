/**
 * The accuracy guardrails (the owner, 2026-10-25: "Add as many server stopping asserts as you can to guard in the way you
 * outlined"): five checks that what visitors read in an employer's answer is what its evidence says, joined into the dev
 * server's guardrails (DevGuardrails.guardrailReport: dev start exits 1; `npm run scoring-versions -- report`) and run at the
 * RELEASE server's start too (refuseLaunchWithoutAccuracy, as LegalChecks' release gate), since these decide what visitors read.
 * Python mirrors them (python/accuracy_guard.py: `hand_score.py add` refuses the same answers, the export and the report);
 * both read accuracy_rules.json and run accuracy_cases.json (python/tests/fixtures), so they cannot drift apart.
 *
 *   citations   every @N on a level and every [N] in a summary is an item of the answer's evidence (the hand answers' own
 *               sources included), and none is an item on its `notme:` line
 *   figures     a level that rests on a number equals the level its figure's band gives: staff_count -> size, helped -> Reach
 *               (a whole count both ways, a part count only raises), the figure in a Philanthropy / Climate / Nature fact
 *               (never above what it sets)
 *   helped      the people-helped count is plausible: not the staff count or a population figure its item states (within 5%),
 *               no meals / visits / trips / riders / discharges / a daily census counted as `people`, a scope on every count
 *   grave       grav=grave needs a matter_tie that counts; legal, grav, status and matter_tie cite one item; not a dismissed
 *               matter; the grave audit's rulings (9.120.0 / 9.121.0) hold
 *   summaries   no person's name or personal detail (PeopleRedaction's rules on the stored text), no pipeline narration, no
 *               banned phrase ("in the evidence"), no negative sentence without a citation
 *   export      every hand answer has its row in data/accuracy_facts.json for its current answer (the ledger facts above need)
 *
 * What the checks need from the hand ledger (the notme: lines, the internal `helped:` counts, the figures read from the facts,
 * the grave rulings) is exported by `python3 python/accuracy_guard.py export` to server/data/accuracy_facts.json, bound to the
 * stored answer it was made for (savedAtMs), as the legal checks are. Design and fixes: guardrails.md "Answer accuracy".
 */
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { getCacheDb } from '../../database/connection.js'
import type { GuardrailCheck } from './DevGuardrails.js'
import { threshold } from './GuardrailThresholds.js'
import { withHandAnswers } from './HandAnswers.js'
import { loadScorecardConfig, type EvidenceSource, type ScorecardConfig } from './CompanyScorecard.js'
import { redactPeople } from './PeopleRedaction.js'
import type { VersionsDb } from './ScoringVersions.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

type Answers = Record<string, any>
export type AccuracyCheckName = 'citations' | 'figures' | 'helped' | 'grave' | 'summaries'
export interface AccuracyProblem { reason: string; message: string }

export interface HelpedFact { state: string; count?: number; unit?: string; people?: number; scope?: string; item?: number; what?: string; years?: number }
export interface AccuracyFacts {
  savedAtMs: number
  notme?: number[]
  helped?: HelpedFact
  popFigures?: number[]
  figures?: Record<string, { expected: string | null; how?: string }>
  ruling?: { decision: string; note?: string; decidedAtMs?: number }
}

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const RULES = JSON.parse(readFileSync(path.join(moduleDir, 'accuracy_rules.json'), 'utf8')) as {
  version: string
  citations: { summaryCitation: string }
  figures: { sizeBands: Array<[number, string]>; reachFloors: Array<[string, number]>; reachOrder: string[]; fromTextQuestions: string[]; metalOrder: string[] }
  helped: { units: Record<string, number>; eventUnits: string[]; staffTolerance: number; populationTolerance: number; populationCue: string; serviceVerbs: string; notPeopleUnits: string; scopes: string[] }
  grave: { allowedTies: string[]; notCountedTies: string[]; dismissedOutcome: string; sameItemFields: Array<[string, string]>; decisionsNotGrave: string[]; decisionsGrave: string[] }
  summaries: { narration: string; narrationExempt: string; banned: string[]; negativeCue: string; absenceWords: string; sentenceSplit: string; abbrev: string; summaryColumns: Record<string, string> }
}
export const ACCURACY_RULES_VERSION = RULES.version

const CITATION = new RegExp(RULES.citations.summaryCitation, 'gi')
const CITATION_ONE = new RegExp(RULES.citations.summaryCitation, 'i')
const NARRATION = new RegExp(RULES.summaries.narration, 'i')
const NARRATION_EXEMPT = new RegExp(RULES.summaries.narrationExempt, 'i')
const BANNED = RULES.summaries.banned.map((p) => new RegExp(p, 'i'))
const NEGATIVE = new RegExp(RULES.summaries.negativeCue, 'i')
const ABSENCE = new RegExp(RULES.summaries.absenceWords, 'i')
const SPLIT = new RegExp(RULES.summaries.sentenceSplit)
const ABBREV = new RegExp(RULES.summaries.abbrev)
const NOT_PEOPLE = new RegExp(RULES.helped.notPeopleUnits, 'i')
const PARTS = ['audit', 'qualityOfLife', 'impact'] as const
const isInt = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v)

export const metalRank = (level: unknown): number => RULES.figures.metalOrder.indexOf(String(level))
const reachRank = (level: unknown): number => RULES.figures.reachOrder.indexOf(String(level))
export const sizeOf = (staff: number): string => RULES.figures.sizeBands.find(([floor]) => staff >= floor)![1]
export const reachOf = (people: number): string | null => RULES.figures.reachFloors.find(([, floor]) => people >= floor)?.[0] ?? null

/** The item numbers a summary cites ([3], [3, 4]; [3-5] reads as 3 and 5, as hand_score.py does). */
export function summaryNumbers(text: string): number[] {
  const out = new Set<number>()
  for (const match of (text ?? '').matchAll(CITATION)) for (const n of match[1].match(/\d+/g) ?? []) out.add(Number(n))
  return [...out].sort((a, b) => a - b)
}

export function sentencesOf(text: string): string[] {
  const out: string[] = []
  for (const part of (text ?? '').trim().split(SPLIT)) {
    if (out.length > 0 && ABBREV.test(out[out.length - 1])) out[out.length - 1] += ` ${part}`
    else out.push(part)
  }
  return out.filter(Boolean)
}

/** [where, n]: every item number the answer's levels cite (`*_source`, the themes' and tags' `source`). */
export function citedFields(answers: Answers): Array<[string, number]> {
  const out: Array<[string, number]> = []
  for (const part of PARTS) {
    const fields = (answers?.[part] ?? {}) as Answers
    for (const [field, value] of Object.entries(fields)) if (field.endsWith('_source') && isInt(value) && value > 0) out.push([`${part}.${field.slice(0, -7)}`, value])
    for (const field of ['complaint_themes', 'praise_themes']) {
      for (const entry of Array.isArray(fields[field]) ? fields[field] : []) if (entry && isInt(entry.source) && entry.source > 0) out.push([`${part}.${field}`, entry.source])
    }
  }
  for (const entry of Array.isArray(answers?.tags) ? answers.tags : []) if (entry && isInt(entry.source) && entry.source > 0) out.push(['tags', entry.source])
  return out
}

// ── The five checks, one function each (the same rules and messages as python/accuracy_guard.py) ───────────────────────────
export function citationProblems(answers: Answers, summaries: Record<string, string>, items: ReadonlySet<number>, notme: readonly number[] = []): AccuracyProblem[] {
  const out: AccuracyProblem[] = []
  const skip = new Set(notme)
  for (const [where, n] of citedFields(answers)) {
    if (skip.has(n)) out.push({ reason: 'level on a notme item', message: `${where}@${n} cites an item on its notme: line` })
    else if (!items.has(n)) out.push({ reason: 'level cites a missing item', message: `${where}@${n} is not an item of the evidence (${items.size} items)` })
  }
  for (const [name, text] of Object.entries(summaries ?? {})) {
    for (const n of summaryNumbers(text)) {
      if (skip.has(n)) out.push({ reason: 'summary cites a notme item', message: `${name} summary cites [${n}], on its notme: line` })
      else if (!items.has(n)) out.push({ reason: 'summary cites a missing item', message: `${name} summary cites [${n}], not an item of the evidence` })
    }
  }
  return out
}

export function figureProblems(answers: Answers, facts?: AccuracyFacts | null): AccuracyProblem[] {
  const out: AccuracyProblem[] = []
  const audit = (answers?.audit ?? {}) as Answers
  const impact = (answers?.impact ?? {}) as Answers
  const staff = isInt(audit.staff_count) ? audit.staff_count : 0
  if (staff > 0 && audit.organisation_size && audit.organisation_size !== 'unknown' && sizeOf(staff) !== audit.organisation_size) {
    out.push({ reason: 'size off staff_count', message: `staff_count ${staff.toLocaleString('en-US')} is ${sizeOf(staff)}, the answer says ${audit.organisation_size}` })
  }
  const helped = facts?.helped
  if (helped?.state === 'counted') {
    const want = reachOf(helped.people ?? 0) ?? 'bronze'
    const have = impact.reach
    const said = `${(helped.count ?? 0).toLocaleString('en-US')} ${helped.unit} = ${(helped.people ?? 0).toLocaleString('en-US')} people: ${want}`
    if (reachRank(have) < reachRank(want)) out.push({ reason: 'reach below its count', message: `reach ${have || 'none'} is below the band of its helped count (${said})` })
    else if (helped.scope === 'whole' && reachRank(have) > reachRank(want)) out.push({ reason: 'reach above its whole count', message: `reach ${have} is above the band of its whole helped count (${said})` })
  }
  for (const [question, read] of Object.entries(facts?.figures ?? {})) {
    const have = impact[question]
    if (metalRank(have) < 0) continue
    const how = read.how ?? ''
    if (read.expected == null && metalRank(have) > metalRank('bronze')) out.push({ reason: 'figure below Bronze', message: `${question} ${have}, but its fact's figure sets less than Bronze (${how})` })
    else if (read.expected != null && metalRank(have) > metalRank(read.expected)) out.push({ reason: 'figure below level', message: `${question} ${have}, but its fact's figure sets ${read.expected} (${how})` })
  }
  return out
}

export function helpedProblems(answers: Answers, facts?: AccuracyFacts | null): AccuracyProblem[] {
  const helped = facts?.helped
  if (!helped || helped.state !== 'counted') return []
  const out: AccuracyProblem[] = []
  const count = helped.count ?? 0
  const staff = isInt(answers?.audit?.staff_count) ? answers.audit.staff_count : 0
  const t = { ...RULES.helped, staffTolerance: threshold('helped_staff_tolerance'), populationTolerance: threshold('helped_population_tolerance') }
  const n = (v: number) => v.toLocaleString('en-US')
  if (staff && Math.abs(count - staff) <= t.staffTolerance * staff) out.push({ reason: 'helped equals staff', message: `helped ${n(count)} is within ${Math.round(t.staffTolerance * 100)}% of its staff count ${n(staff)}: staff are not the people helped` })
  for (const pop of facts?.popFigures ?? []) {
    if (pop && Math.abs(count - pop) <= t.populationTolerance * pop) {
      out.push({ reason: 'helped equals population', message: `helped ${n(count)} is within ${Math.round(t.populationTolerance * 100)}% of the population figure ${n(pop)} its item states` })
      break
    }
  }
  // 9.127.0 (scoringGuide 10.80): an event unit (visits, uses) is never people, whatever it counts; `people` is refused when
  // what it counts is an event (meals, visits, trips, riders, discharges, a daily census).
  if (t.eventUnits.includes(String(helped.unit))) {
    out.push({ reason: 'events counted as people', message: `unit ${helped.unit} is an event count: events (meals, visits, trips, riders, discharges, a daily census) are never people helped (9.127.0)` })
  } else if (helped.unit === 'people' && NOT_PEOPLE.test(helped.what ?? '')) {
    out.push({ reason: 'events counted as people', message: `unit people, but what is counted is "${(helped.what ?? '').slice(0, 80)}": events (meals, visits, trips, riders, discharges, a daily census) are visits or uses, never people` })
  }
  if (!t.scopes.includes(String(helped.scope))) out.push({ reason: 'no scope', message: 'a counted helped says scope=whole or scope=part' })
  return out
}

export function graveProblems(answers: Answers, facts?: AccuracyFacts | null): AccuracyProblem[] {
  const audit = (answers?.audit ?? {}) as Answers
  const impact = (answers?.impact ?? {}) as Answers
  const g = RULES.grave
  const out: AccuracyProblem[] = []
  const grave = audit.allegation_gravity === 'grave'
  if (grave) {
    if (!g.allowedTies.includes(impact.matter_tie)) out.push({ reason: 'grave without a counted tie', message: `grav=grave with matter_tie ${impact.matter_tie || '(none)'}: it needs one of ${g.allowedTies.join(', ')}` })
    const cited: Array<[string, number | null]> = g.sameItemFields.map(([part, field]) => {
      const n = answers?.[part]?.[`${field}_source`]
      return [`${part}.${field}`, isInt(n) && n > 0 ? n : null]
    })
    if (new Set(cited.map(([, n]) => n)).size !== 1 || cited.some(([, n]) => n === null)) {
      out.push({ reason: 'grave cites different items', message: `legal, grav, status and matter_tie must cite one item: ${cited.map(([k, v]) => `${k}@${v}`).join(', ')}` })
    }
    if (impact.legal_outcome === g.dismissedOutcome) out.push({ reason: 'grave on a dismissed matter', message: 'grav=grave but the matter was dismissed or decided for the employer' })
  }
  const ruling = facts?.ruling
  if (ruling) {
    const note = (ruling.note ?? '').slice(0, 140)
    if (g.decisionsNotGrave.includes(ruling.decision) && grave) out.push({ reason: 'ruling: not grave', message: `the grave audit's ruling (${note}) says not grave; the answer still is` })
    if (g.decisionsGrave.includes(ruling.decision) && !grave) out.push({ reason: 'ruling: grave', message: `the grave audit's ruling (${note}) says grave; the answer is not` })
  }
  return out
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** `employer`'s name is taken out before the negative cue is looked for ("Department of Toxic Substances Control"). */
export function summaryProblems(summaries: Record<string, string>, employer = ''): AccuracyProblem[] {
  const out: AccuracyProblem[] = []
  const own = employer ? new RegExp(escapeRegExp(employer), 'gi') : null
  for (const [name, text] of Object.entries(summaries ?? {})) {
    for (const s of sentencesOf(text)) {
      const bare = own ? s.replace(own, ' ') : s
      if (NARRATION.test(s) && !NARRATION_EXEMPT.test(s)) out.push({ reason: 'narrates the scoring', message: `${name}: "${s.slice(0, 110)}"` })
      else if (BANNED.some((b) => b.test(s))) out.push({ reason: 'banned phrase', message: `${name}: "${s.slice(0, 110)}"` })
      if (!CITATION_ONE.test(s) && NEGATIVE.test(bare) && !ABSENCE.test(bare)) {
        out.push({ reason: 'negative sentence without a citation', message: `${name}: "${s.slice(0, 110)}"` })
      }
    }
  }
  return out
}

/** The server-only part of the summaries check: PeopleRedaction's rules on the stored text (names, personal details). */
export function personProblems(summaries: Record<string, string>, employer = ''): AccuracyProblem[] {
  const out: AccuracyProblem[] = []
  for (const [name, text] of Object.entries(summaries ?? {})) {
    const redaction = redactPeople(text ?? '', employer.trim().toLowerCase())
    for (const person of redaction.names) out.push({ reason: 'names a person', message: `${name}: ${person}` })
    for (const sentence of redaction.dropped) out.push({ reason: 'personal detail about a person', message: `${name}: "${sentence.slice(0, 100)}"` })
  }
  return out
}

export function answerProblems(input: { answers: Answers; summaries: Record<string, string>; items: ReadonlySet<number>; notme?: readonly number[]; facts?: AccuracyFacts | null; employer?: string; people?: boolean }): Record<AccuracyCheckName, AccuracyProblem[]> {
  return {
    citations: citationProblems(input.answers, input.summaries, input.items, input.notme ?? []),
    figures: figureProblems(input.answers, input.facts),
    helped: helpedProblems(input.answers, input.facts),
    grave: graveProblems(input.answers, input.facts),
    summaries: [...summaryProblems(input.summaries, input.employer ?? ''), ...(input.people ? personProblems(input.summaries, input.employer ?? '') : [])],
  }
}

// ── The exported facts ─────────────────────────────────────────────────────────────────────────────────────────────────────
const FACTS_FILES = [path.resolve(moduleDir, '../../../data/accuracy_facts.json'), path.resolve(moduleDir, '../../data/accuracy_facts.json')]
let factsOverride: string | null | undefined

/** For tests: this file (or none: null) in place of data/accuracy_facts.json (undefined: the default again). */
export function setAccuracyFactsFileForTesting(file: string | null | undefined): void {
  factsOverride = file
}

export function readAccuracyFacts(): { employers: Map<string, AccuracyFacts>; exportedAt: string; present: boolean } {
  const file = factsOverride === undefined ? FACTS_FILES.find((f) => existsSync(f)) : factsOverride ?? undefined
  if (!file || !existsSync(file)) return { employers: new Map(), exportedAt: '', present: false }
  const parsed = JSON.parse(readFileSync(file, 'utf8')) as { exportedAt?: string; employers?: Record<string, AccuracyFacts> }
  return { employers: new Map(Object.entries(parsed.employers ?? {})), exportedAt: String(parsed.exportedAt ?? ''), present: true }
}

// ── Reading the stored answers ─────────────────────────────────────────────────────────────────────────────────────────────
interface Row { key: string; name: string; answers: string | null; saved: number | null; items: string | null; audit?: string | null; impact?: string | null; qol?: string | null }

function hasColumn(db: VersionsDb, table: string, column: string): boolean {
  try {
    return (db.prepare(`PRAGMA table_info(${table})`).all() as Array<{ name?: string }>).some((c) => c.name === column)
  } catch {
    return false
  }
}

function handKeys(db: VersionsDb): Set<string> {
  const out = new Set<string>()
  try {
    const rows = db.prepare(`SELECT key, local_id FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 ORDER BY applied_at_ms`).all() as Array<{ key: string; local_id: string }>
    const latest = new Map<string, string>()
    for (const row of rows) latest.set(row.key, String(row.local_id ?? ''))
    for (const [key, localId] of latest) if (localId.startsWith('hand-')) out.add(key)
  } catch {
    // No batch tables: nothing is a hand answer.
  }
  return out
}

export interface AccuracyEmployer { key: string; name: string; problems: Record<AccuracyCheckName, AccuracyProblem[]> }
export interface AccuracyResult { stored: number; employers: AccuracyEmployer[]; handAnswers: number; withoutExport: string[]; exportPresent: boolean; exportedAt: string }

/** Every stored scorecard through the five checks (hand answers' overlay merged in; the exported facts used only for the answer they were made for). */
export function accuracyScan(db: VersionsDb, config: ScorecardConfig, facts = readAccuracyFacts()): AccuracyResult {
  const summaries = hasColumn(db, 'scraped_employer_cache', 'ai_red_flag_summary')
  const rows = db.prepare(`SELECT employer_key AS key, name, json_extract(scorecard_json, '$.answers') AS answers, json_extract(scorecard_json, '$.savedAtMs') AS saved,
      (SELECT json_group_array(json_extract(value, '$.n')) FROM json_each(scorecard_json, '$.sources')) AS items
      ${summaries ? ', ai_red_flag_summary AS audit, ai_impact_summary AS impact, employee_qol_summary AS qol' : ''}
    FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as unknown as Row[]
  const hand = handKeys(db)
  const employers: AccuracyEmployer[] = []
  const withoutExport: string[] = []
  const left = unloadedEmployerKeys()   // not loaded: another pipeline version (UnloadedEmployers.ts)
  for (const row of rows.filter((r) => !left.has(r.key))) {
    let answers: Answers = {}
    let numbers: number[] = []
    try {
      answers = (JSON.parse(String(row.answers ?? '{}')) as Answers | null) ?? {}
      numbers = (JSON.parse(String(row.items ?? '[]')) as unknown[]).filter(isInt)
    } catch {
      answers = {}
    }
    const savedAtMs = Number(row.saved) || 0
    const merged = withHandAnswers(config, row.key, { answers, sources: numbers.map((n) => ({ n }) as EvidenceSource), savedAtMs })
    const entry = facts.employers.get(row.key)
    const mine = entry && entry.savedAtMs === savedAtMs ? entry : null
    if (hand.has(row.key) && !mine) withoutExport.push(row.key)
    const problems = answerProblems({
      answers: merged.answers, items: new Set(merged.sources.map((s) => s.n)), notme: mine?.notme ?? [], facts: mine, employer: row.name || row.key, people: true,
      summaries: { audit: String(row.audit ?? ''), impact: String(row.impact ?? ''), qol: String(row.qol ?? '') },
    })
    if (Object.values(problems).some((list) => list.length > 0)) employers.push({ key: row.key, name: row.name || row.key, problems })
  }
  return { stored: rows.length, employers, handAnswers: hand.size, withoutExport: withoutExport.sort(), exportPresent: facts.present, exportedAt: facts.exportedAt }
}

// ── The guardrail checks ───────────────────────────────────────────────────────────────────────────────────────────────────
const EXAMPLES = 20
const FIXES: Record<AccuracyCheckName, string> = {
  citations: 'record the answer again with its citations on items it has (python3 python/hand_score.py update KEY; an item on its notme: line is another organisation\'s: cite another or drop the claim); a summary [N] naming a notme item is a sentence to rewrite from an item that is this employer\'s',
  figures: 'a size off its staff count: re-answer size from the staff count (hand_score.py update KEY); Reach below its helped count: python3 python/hand_score.py update KEY (add raises Reach to the count\'s band); a Philanthropy / Climate / Nature level above what its fact\'s figure sets: lower the level or cite a fact with the figure (python/medal_steps.py level_for)',
  helped: 'rewrite the helped: line (python3 python/hand_score.py update KEY): the people reached by its people-serving work in a year, never staff or the area\'s population, events as visits / uses, `scope=whole` or `scope=part`',
  grave: 'settle the grave matter by scoringGuide 8.8-8.9 and record it again (python3 python/hand_score.py update KEY): legal, grav, status and `x: matter_tie=` on one item, a tie that counts (finding_of_fault, settled, alleged_or_pending), nothing dismissed; the audit\'s rulings are in python/experiments/grave_audit_2026_10_24/out/decisions_*.tsv',
  summaries: 'rewrite the summary sentences (python3 python/hand_score.py update KEY): no name (its role), say "in the search results" never "in the evidence", no scoring talk (medals, levels, rules), cite every negative sentence [n]',
}
const TITLES: Record<AccuracyCheckName, string> = {
  citations: 'every cited item exists',
  figures: 'figures match levels',
  helped: 'people helped is plausible',
  grave: 'grave consistency',
  summaries: 'clean summaries',
}
const EXPORT_FIX = 'python3 python/accuracy_guard.py export (writes server/data/accuracy_facts.json from the hand ledger; run it after the answers are applied)'
const topExamples = (items: string[]) => (items.length > EXAMPLES ? `${items.slice(0, EXAMPLES).join('; ')}; ... (${items.length})` : items.join('; '))

export function accuracyChecksFrom(result: AccuracyResult): GuardrailCheck[] {
  const checks: GuardrailCheck[] = (Object.keys(TITLES) as AccuracyCheckName[]).map((check) => {
    const failing = result.employers.filter((e) => e.problems[check].length > 0)
    const reasons = new Map<string, number>()
    for (const e of failing) for (const p of e.problems[check]) reasons.set(p.reason, (reasons.get(p.reason) ?? 0) + 1)
    const lines = [...reasons.entries()].sort((a, b) => b[1] - a[1]).map(([reason, n]) => `FAIL ${reason}: ${n}`)
    if (failing.length > 0) lines.push(`examples: ${topExamples(failing.map((e) => `${e.key} (${e.problems[check][0].message.slice(0, 150)})`))}`)
    return {
      name: `accuracy: ${TITLES[check]}`,
      ok: failing.length === 0,
      summary: `${result.stored} stored scorecards: ${failing.length} fail (${[...reasons.values()].reduce((a, b) => a + b, 0)} findings).`,
      lines,
      ...(failing.length > 0 ? { fix: FIXES[check] } : {}),
    }
  })
  const missing = result.withoutExport
  checks.push({
    name: 'accuracy: ledger facts exported',
    ok: result.exportPresent && missing.length === 0,
    summary: !result.exportPresent ? 'data/accuracy_facts.json is missing: the notme, helped, figure and ruling checks cannot run.'
      : `${result.handAnswers} hand answers: ${missing.length} without a row in the export (${result.exportedAt || 'no date'}) made for their current answer.`,
    lines: missing.length > 0 ? [`examples: ${topExamples(missing)}`] : [],
    ...(!result.exportPresent || missing.length > 0 ? { fix: EXPORT_FIX } : {}),
  })
  return checks
}

let checksOverride: GuardrailCheck[] | undefined
/** For tests of other guardrails: these checks in place of the real ones (undefined: the real ones again). */
export function setAccuracyChecksForTesting(checks: GuardrailCheck[] | undefined): void {
  checksOverride = checks
}

/** DevGuardrails.guardrailReport: the six accuracy checks. */
export function accuracyChecks(db: VersionsDb, config: ScorecardConfig = loadScorecardConfig()): GuardrailCheck[] {
  return checksOverride ?? accuracyChecksFrom(accuracyScan(db, config))
}

// ── The release server's gate ─────────────────────────────────────────────────────────────────────────────────────────────
const isProduction = () => process.env.NODE_ENV === 'production'

export function formatAccuracyFailure(checks: readonly GuardrailCheck[]): string {
  const failed = checks.filter((c) => !c.ok)
  const lines = [`[Accuracy] ${failed.length} of ${checks.length} accuracy checks fail: ${failed.map((c) => c.name).join(', ')}.`]
  for (const check of failed) {
    lines.push(`  FAIL ${check.name}: ${check.summary}`)
    for (const line of check.lines) lines.push(`         ${line}`)
    if (check.fix) lines.push(`         to fix: ${check.fix}`)
  }
  lines.push('  The whole design and every fix: guardrails.md (repository root), the section "Answer accuracy".')
  return lines.join('\n')
}

/**
 * index.ts, before the server listens: on the release server (NODE_ENV=production) the accuracy checks must hold or the server
 * exits 1 with the counts, 20 examples and what to run (the owner, 2026-10-25: these decide what visitors read). Dev: nothing
 * here (the dev server runs them with its other guardrails).
 */
export function refuseLaunchWithoutAccuracy(exit: (code: number) => never | void = (code) => process.exit(code), options: { db?: VersionsDb; config?: ScorecardConfig; production?: boolean } = {}): GuardrailCheck[] | null {
  if (!(options.production ?? isProduction())) return null
  try {
    const checks = accuracyChecks(options.db ?? (getCacheDb() as unknown as VersionsDb), options.config)
    if (checks.every((c) => c.ok)) {
      console.log(`[Accuracy] release gate: all ${checks.length} accuracy checks hold.`)
      return checks
    }
    console.error(formatAccuracyFailure(checks))
    console.error('[Accuracy] The release server does not launch (the owner, 2026-10-25: the accuracy checks decide what visitors read).')
    exit(1)
    return checks
  } catch (error) {
    console.error('[Accuracy] The accuracy checks could not run:', error)
    exit(1)
    return null
  }
}
