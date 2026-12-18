/**
 * Guardrails batch 3 (the owner, 2026-10-25: "as much data integrity as possible, with server-stopping asserts"): the stored scores,
 * the live configuration, the data around them. Registered in DevGuardrails.guardrailReport (dev start exit 1, `npm run
 * scoring-versions -- report`); the configuration-level ones also stop the PRODUCTION start (refuseLaunchOnConfigFailure, the legal
 * double check's release-gate pattern). The medal-purity checks (M1-M12) are MedalPurityGuardrails.ts. guardrails.md, "Batch 3".
 *
 *   18 scores reproduce     every stored score is what today's configuration computes from the stored answers
 *   19 config invariants    medal order (layer.orders vs the scorecard's levels), Climate never lowered, every typed row names a real type
 *                           and a question that type is asked, the balance and the questions name real types
 *   20 file schemas         every config / export file the server reads parses and has its required shape; the version stamps agree
 *                           and the files' hashes are the ones pipeline_version.json recorded      (also production)
 *   22 no name clashes      no two scored keys whose cleaned names (case, punctuation, legal suffix) match
 *   23 no orphan scorecards every scorecard's employer still has jobs in the search index (after renames)
 *   24 no test artefacts    no test employer ("scorecard test co 54828") in the scorecards or the index
 *   25 index = scorecards   the search index's employer for a scored key is the same employer (name key), so score and hide state agree
 *   28 no impossible dates  no zero or future timestamp on an answer, an employer record or a legal check
 *   29 disk floor           free space on the data volume is at least DISK_FLOOR_GB
 *   30 scraping compliance  no stored job of a blocked or paused source; no browser User-Agent in the server's code
 *   (21 version history, 27 release notes and the ledgers' dates are Python: python/guardrails_batch3.py -> cache/guardrails_batch3.json)
 */
import { createHash } from 'node:crypto'
import { existsSync, readdirSync, readFileSync, statfsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import BetterDatabase from 'better-sqlite3'
import { getBlockedSource, getPausedSource, BLOCKED_SOURCES, PAUSED_SOURCES } from '../../scraping/core/SourceCompliance.js'
import { SEARCH_INDEX_FILE } from '../../searchIndex/searchIndexPaths.js'
import { categoryBalance } from './CategoryBalanceLayer.js'
import { loadScorecardConfig, scorecardConfigDir, scoreScorecard, SCORE_NAMES, type ScorecardConfig, type ScorecardAnswers } from './CompanyScorecard.js'
import { type GuardrailCheck, type StoredAnswer } from './DevGuardrails.js'
import { pythonCheckMaxAgeHours, threshold } from './GuardrailThresholds.js'
import { NUMERIC_MEDAL_KEYS } from './NumericMedals.js'
import { loadSummaryTerms, scanSummaries } from './SummaryFlags.js'
import { withHandAnswers } from './HandAnswers.js'
import {
  answerChecks, configMedalChecks, medalLadders, medalScanner, numbersLineUpData, topExamples, verdict, type BatchResult, type Failing,
} from './MedalPurityGuardrails.js'
import { askedOfType, getTypeQuestions, type TypeQuestions } from './ScoreLayer.js'
import { currentVersions, type VersionsDb } from './ScoringVersions.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

export type { BatchResult, Failing }
const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const isProduction = () => process.env.NODE_ENV === 'production'
const DAY_MS = 86_400_000


// ── 19: live-config invariants ─────────────────────────────────────────────────────────────────────────────────────────
export function configInvariantsCheck(config: ScorecardConfig = loadScorecardConfig(), typeQuestions: TypeQuestions | null = getTypeQuestions()): BatchResult {
  const failing: Failing = []
  const add = (key: string, detail: string) => failing.push([key, detail])
  const types = typeQuestions?.types ?? {}
  const layer = config.layer
  // Medal order: the order guard's `orders` (best level first) follow the scorecard's goodness for the same question.
  const goodness = new Map<string, Map<string, number>>()
  for (const score of SCORE_NAMES) for (const q of config.questions[score]) {
    const map = goodness.get(q.key) ?? new Map<string, number>()
    for (const l of q.levels) if (typeof l.goodness === 'number') map.set(l.name, l.goodness)
    goodness.set(q.key, map)
  }
  for (const [question, order] of Object.entries(layer?.orders ?? {})) {
    const g = goodness.get(question)
    if (!g || g.size === 0) continue
    const known = order.filter((l) => g.has(l))
    for (let i = 1; i < known.length; i++) if (g.get(known[i])! > g.get(known[i - 1])! + 1e-9) add(`layer.orders.${question}`, `${known[i]} (goodness ${g.get(known[i])}) is listed after ${known[i - 1]} (${g.get(known[i - 1])})`)
  }
  // Typed rows and typed affines name a real type and a question that type is asked.
  for (const score of SCORE_NAMES) {
    for (const type of Object.keys(layer?.scores[score]?.typed ?? {})) if (!types[type]) add(`layer.scores.${score}.typed.${type}`, 'not a configured organisation type')
    for (const row of layer?.scores[score]?.rows ?? []) {
      if (!row.onlyType) continue
      if (!types[row.onlyType]) add(`layer.scores.${score}.rows ${row.question}`, `onlyType ${row.onlyType} is not a configured type`)
      else if (row.field && !askedOfType(row.field, row.onlyType)) add(`layer.scores.${score}.rows ${row.question}`, `typed ${row.onlyType} but ${row.field} is not asked of that type`)
      if (!row.field && !row.derived) add(`layer.scores.${score}.rows ${row.question}`, 'a typed row without a field')
    }
  }
  for (const type of Object.keys(layer?.overall.typePoints ?? {})) if (!types[type] && type !== 'none_found') add(`layer.overall.typePoints.${type}`, 'not a configured type')
  for (const type of [...(layer?.overall.careTypes ?? []), ...(layer?.overall.harmfulTypes ?? [])]) if (!types[type]) add(`layer.overall ${type}`, 'not a configured type')
  // The questions each type lists have wording (the tray cannot show a question without a label).
  const labelled = new Set([...Object.keys(layer?.labels?.questions ?? {}), ...Object.keys(config.labels?.questions ?? {})])
  for (const [type, info] of Object.entries(types)) for (const field of info.questions) if (!labelled.has(field)) add(`type_questions.${type}`, `${field} has no label in layer.labels or scorecard labels`)
  // The balance and Climate never lowered.
  const balance = categoryBalance()
  if (balance) {
    for (const type of Object.keys(balance.types)) if (!types[type]) add(`category_balance.types.${type}`, 'not a configured type')
    for (const rule of balance.purposeRules ?? []) if (!types[rule.type]) add(`category_balance.purposeRules`, `${rule.type} is not a configured type`)
    const never = new Set((balance as unknown as { neverLower?: string[] }).neverLower ?? [])
    for (const category of never) {
      const own = balance.purposeCategories?.[category]
      if (own && own.points < 0) add(`category_balance.purposeCategories.${category}`, `lowered by ${own.points} but is never lowered`)
      for (const [type, e] of Object.entries(balance.types)) if ((e.categories ?? []).includes(category) && e.points < 0) add(`category_balance.types.${type}`, `its category ${category} is never lowered but the type gets ${e.points}`)
    }
  }
  const medals = config.medals
  if (medals) for (const q of medals.questions) {
    const none = q.levels.find((l) => l.name === medals.noneFound)
    if (none && none.points < 0) add(`medals.${q.key}`, `${none.name} scores ${none.points}`)
  }
  return verdict('19 live-config invariants', failing, 'medal order, Climate never lowered, every typed row names a real type and a question it is asked: all hold.',
    `${failing.length} live-configuration invariants broken.`,
    'python3 python/experiments/tools/order_guard.py apply after any refit; type names come from type_questions.json (python/experiments/consistency_2026_10_22/export_types.py); the balance from python/category_balance.py')
}

// ── 20: schemas and version stamps ─────────────────────────────────────────────────────────────────────────────────────
type Shape = Record<string, 'string' | 'number' | 'object' | 'array' | 'boolean'>
const SCHEMAS: Record<string, Shape> = {
  'scorecard.json': { promptVersion: 'string', scorecardVersion: 'string', unknown: 'string', questions: 'object', numbers: 'object', penalties: 'array', medals: 'object' },
  'layer.json': { weightsVersion: 'string', pipelineVersion: 'string', scores: 'object', weights: 'object', labels: 'object', overall: 'object', orders: 'object' },
  'type_questions.json': { types: 'object', groups: 'object', askedWhen: 'object' },
  'category_balance.json': { weightsVersion: 'string', pipelineVersion: 'string', target: 'number', k: 'number', types: 'object', purposeRules: 'array', purposeCategories: 'object' },
  'tray_wording.json': { questions: 'object' },
  'display_layer.json': { weightsVersion: 'string', audit: 'array', qualityOfLife: 'array' },
  'pipeline_version.json': { version: 'string', weightsVersion: 'string', weightFiles: 'object' },
  'research.json': {},
  'schema.json': {},
}
const SIDE_FILES: Record<string, Shape> = { 'number_bands.json': { pay: 'object', size: 'object', reach: 'object' }, 'accuracy_rules.json': { version: 'string', citations: 'object', figures: 'object' } }

const kindOf = (v: unknown) => (Array.isArray(v) ? 'array' : v === null ? 'null' : typeof v)
const SEMVER = /^\d+\.\d+\.\d+/
const semverParts = (v: string) => (v.match(/^(\d+)\.(\d+)\.(\d+)/) ?? []).slice(1).map(Number)
const semverLE = (a: string, b: string) => {
  const [x, y] = [semverParts(a), semverParts(b)]
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] < y[i]
  return true
}

export function fileSchemasCheck(dir = configDirOrEmpty(), sideDir = moduleDir, dataDir = path.resolve(moduleDir, '../../../data')): BatchResult {
  const failing: Failing = []
  const add = (key: string, detail: string) => failing.push([key, detail])
  const parsed: Record<string, any> = {}
  for (const [file, shape] of Object.entries(SCHEMAS)) {
    const full = path.join(dir, file)
    if (!dir || !existsSync(full)) { add(file, 'missing'); continue }
    try {
      parsed[file] = JSON.parse(readFileSync(full, 'utf8'))
    } catch (error) {
      add(file, `does not parse: ${String(error).slice(0, 80)}`)
      continue
    }
    for (const [field, kind] of Object.entries(shape)) if (kindOf(parsed[file]?.[field]) !== kind) add(`${file}.${field}`, `expected ${kind}, found ${kindOf(parsed[file]?.[field])}`)
  }
  for (const [file, shape] of Object.entries(SIDE_FILES)) {
    const full = path.join(sideDir, file)
    if (!existsSync(full)) { if (file === 'number_bands.json') add(file, 'missing'); continue }
    try {
      const data = JSON.parse(readFileSync(full, 'utf8'))
      for (const [field, kind] of Object.entries(shape)) if (kindOf(data?.[field]) !== kind) add(`${file}.${field}`, `expected ${kind}, found ${kindOf(data?.[field])}`)
    } catch (error) {
      add(file, `does not parse: ${String(error).slice(0, 80)}`)
    }
  }
  const legal = path.join(dataDir, 'legal_checks.json')
  if (existsSync(legal)) {
    try {
      const data = JSON.parse(readFileSync(legal, 'utf8'))
      if (kindOf(data?.employers) !== 'object') add('legal_checks.json.employers', `expected object, found ${kindOf(data?.employers)}`)
    } catch (error) {
      add('legal_checks.json', `does not parse: ${String(error).slice(0, 80)}`)
    }
  }
  // Version stamps agree: one weights version across the weights files and pipeline_version.json; the fitted-under pipeline versions
  // are semantic versions no newer than the current one; the weight files are the ones the export hashed.
  const pv = parsed['pipeline_version.json']
  if (pv) {
    const weights = pv.weightsVersion
    for (const file of ['layer.json', 'category_balance.json', 'display_layer.json']) {
      const w = parsed[file]?.weightsVersion
      if (w !== undefined && w !== weights) add(`${file}.weightsVersion`, `${w} but pipeline_version.json says ${weights}`)
    }
    if (!SEMVER.test(String(pv.version))) add('pipeline_version.json.version', `${pv.version} is not a semantic version`)
    for (const file of ['layer.json', 'category_balance.json']) {
      const fitted = parsed[file]?.pipelineVersion
      if (fitted !== undefined && SEMVER.test(String(pv.version)) && (!SEMVER.test(String(fitted)) || !semverLE(String(fitted), String(pv.version)))) add(`${file}.pipelineVersion`, `${fitted} is not at or before the current ${pv.version}`)
    }
    for (const [file, hash] of Object.entries<string>(pv.weightFiles ?? {})) {
      const full = path.join(dir, file)
      if (!existsSync(full)) { add(`pipeline_version.json.weightFiles.${file}`, 'file missing'); continue }
      const actual = createHash('sha256').update(readFileSync(full)).digest('hex')
      if (actual !== hash) add(`pipeline_version.json.weightFiles.${file}`, `sha256 ${actual.slice(0, 12)} but the export recorded ${String(hash).slice(0, 12)}: the weights changed without a weights bump`)
    }
    const live = currentVersions()
    if (live && live.version !== pv.version) add('pipeline_version.json', `loaded ${live.version} but the file says ${pv.version}`)
  }
  if (parsed['scorecard.json'] && parsed['schema.json'] && parsed['scorecard.json'].promptVersion && typeof parsed['schema.json'] === 'object') {
    const schemaVersion = parsed['schema.json'].promptVersion ?? parsed['schema.json'].version
    if (schemaVersion !== undefined && schemaVersion !== parsed['scorecard.json'].promptVersion) add('schema.json', `prompt version ${schemaVersion} but scorecard.json says ${parsed['scorecard.json'].promptVersion}`)
  }
  return verdict('20 file schemas and version stamps', failing, `${Object.keys(SCHEMAS).length + Object.keys(SIDE_FILES).length} config files parse, have their shape, and the version stamps and file hashes agree.`,
    `${failing.length} config/export file problems (shape, parse, version stamp or hash).`,
    'python3 python/pipeline_version.py export (rewrites pipeline_version.json and the stamps); re-export the file named from its python source; never edit a generated file by hand')
}

function configDirOrEmpty(): string {
  try {
    return scorecardConfigDir()
  } catch {
    return ''
  }
}

// ── 29: disk floor ─────────────────────────────────────────────────────────────────────────────────────────────────────
export function freeGb(dir: string): number {
  const s = statfsSync(dir)
  return (s.bavail * s.bsize) / 1e9
}

export function diskFloorCheck(dir = path.resolve(moduleDir, '../../../cache'), floorGb = threshold('disk_floor_gb'), free: (dir: string) => number = freeGb): BatchResult {
  let gb = 0
  try {
    gb = free(existsSync(dir) ? dir : path.resolve(moduleDir, '../../..'))
  } catch (error) {
    return verdict('29 disk floor', [[dir, `cannot read free space: ${String(error).slice(0, 60)}`]], '', 'the free space of the data volume cannot be read.', 'check the volume')
  }
  const failing: Failing = gb < floorGb ? [[dir, `${gb.toFixed(1)} GB free`]] : []
  return verdict('29 disk floor', failing, `${gb.toFixed(1)} GB free on the data volume (floor ${floorGb} GB).`,
    `only ${gb.toFixed(1)} GB free on the data volume (floor ${floorGb} GB): the dev server and the scoring tools stop here.`,
    'free space: checkpoint the WAL files (sqlite-wal-disk-space), clear server/cache/http, old backups; then start again')
}

// ── 30: scraping compliance ────────────────────────────────────────────────────────────────────────────────────────────
const BROWSER_UA = /Mozilla\/\d|AppleWebKit|Chrome\/\d|Safari\/\d|Gecko\//
const UA_ALLOWED = new Set(['ScraperIdentity.ts', 'RobotsPolicy.ts'])   // the files that recognise browser strings in order to refuse them

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) { if (entry.name !== 'node_modules') sourceFiles(full, out) }
    else if (/\.ts$/.test(entry.name) && !/\.test\.ts$/.test(entry.name) && !UA_ALLOWED.has(entry.name)) out.push(full)
  }
  return out
}

export function complianceCheck(db: VersionsDb | null, srcDir = path.resolve(moduleDir, '../..')): BatchResult {
  const failing: Failing = []
  let blocked = 0
  if (db) {
    for (const [source, kind] of [...Object.keys(BLOCKED_SOURCES).map((s) => [s, 'blocked'] as const), ...Object.keys(PAUSED_SOURCES).map((s) => [s, 'paused'] as const)]) {
      if (!getBlockedSource(source) && !getPausedSource(source)) continue
      blocked++
      let row: unknown
      try {
        row = db.prepare('SELECT 1 AS x FROM scraped_jobs WHERE component_name = ? LIMIT 1').get(source)
      } catch {
        return verdict('30 scraping compliance', [], '', '', '', ['scraped_jobs not readable here: skipped'])
      }
      if (row) failing.push([source, `${kind} source has stored jobs`])
    }
  }
  let files = 0
  if (existsSync(srcDir)) {
    for (const file of sourceFiles(srcDir)) {
      files++
      const text = readFileSync(file, 'utf8')
      const line = text.split('\n').findIndex((l) => BROWSER_UA.test(l) && /user-?agent/i.test(l))
      if (line >= 0) failing.push([path.relative(srcDir, file), `browser User-Agent on line ${line + 1}`])
    }
  }
  return verdict('30 scraping compliance', failing, `${blocked} blocked/paused sources have no stored jobs; no browser User-Agent in ${files} server source files (scraperFetch sends our crawler's on every request).`,
    `${failing.length} scraping-compliance violations (blocked sources with stored jobs, browser User-Agents).`,
    'ScrapingPolicy.md: SourcePurge deletes a blocked source\'s jobs at the dev server start; remove any browser User-Agent (scraperFetch sets SCRAPER_USER_AGENT); never scrape a source whose terms forbid it')
}

// ── name clashes, test artefacts ───────────────────────────────────────────────────────────────────────────────────────
const LEGAL_SUFFIX = /\b(?:inc|incorporated|llc|ltd|limited|gmbh|corp|corporation|co|company|plc|ag|sa|bv|nv|pty|pte|the|ab|oy|as|sarl|srl|spa|llp|lp)\b/g
export function cleanedName(name: string): string {
  return name.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/&/g, ' and ').replace(/[^\p{L}\p{N}]+/gu, ' ').replace(LEGAL_SUFFIX, ' ').replace(/\s+/g, ' ').trim()
}

export function nameClashCheck(rows: ReadonlyArray<{ key: string; name: string }>): BatchResult {
  const groups = new Map<string, string[]>()
  for (const r of rows) {
    const cleaned = cleanedName(r.name || r.key)
    if (!cleaned) continue
    groups.set(cleaned, [...(groups.get(cleaned) ?? []), r.key])
  }
  const failing: Failing = []
  for (const [cleaned, keys] of groups) if (keys.length > 1) failing.push([keys.join(' | '), `clean name "${cleaned}"`])
  return verdict('22 no name clashes', failing, `${rows.length} scored keys: no two share a cleaned name.`,
    `${failing.length} groups of scored keys share a cleaned name (${failing.reduce((n, f) => n + f[0].split(' | ').length, 0)} keys).`,
    'merge or split the clash by hand: data/employer-renames.txt (Source|Name|New name), then drop the duplicate scorecard (standing permission, fix-name-clashes-by-hand)')
}

export const TEST_ARTEFACT = /\b(?:scorecard|employer|company)\s+test\b|\btest\s+(?:co|company|employer)\b\s*\d*|\btest[\s_-]?\d{4,}\b|\blorem ipsum\b|\bdummy employer\b|\bfixture (?:co|employer)\b/i

export function testArtefactCheck(names: ReadonlyArray<[where: string, key: string, name: string]>): BatchResult {
  const failing: Failing = names.filter(([, key, name]) => TEST_ARTEFACT.test(name) || TEST_ARTEFACT.test(key)).map(([where, key, name]) => [key, `${where}: ${name}`])
  return verdict('24 no test artefacts', failing, `no test employer among ${names.length} scored or indexed names.`,
    `${failing.length} test artefacts in the live data.`,
    'delete the test employer\'s scorecard and cache row (server tests used to write the live DB: connection.ts now redirects them); never by directory checkout')
}

// ── the stored-scorecard pass ──────────────────────────────────────────────────────────────────────────────────────────
interface Row {
  employer_key: string; name: string; scorecard_json: string; ai_summary: string; ai_red_flag_summary: string; ai_impact_summary: string; employee_qol_summary: string
  ai_score: number; ai_impact_score: number; employee_qol_score: number; updated_at_ms: number; legal_check_at?: number
}

/** N2: the medals whose level is set by a number get a `<question>_number` field in impact (null when unfilled); python/medal_numbers.py. */
export const NUMERIC_MEDALS = NUMERIC_MEDAL_KEYS

export interface Batch3Options {
  indexFile?: string | null
  now?: number
  /** Skip the (slow) rescoring of 18; a test's tiny database does not need it skipped. */
  skipRescore?: boolean
}

// The search index is better-sqlite3's file (SqliteLibraries.test.ts): node:sqlite on it beside the runner's better-sqlite3
// handle truncated its -shm under the runner (SIGBUS in walIndexAppend, the apply runner, 2026-10-26).
function openIndex(file: string | null | undefined): BetterDatabase.Database | null {
  if (file === null || !file || !existsSync(file)) return null
  try {
    return new BetterDatabase(file, { readonly: true, fileMustExist: true })
  } catch {
    return null
  }
}

export interface Batch3Pass { results: BatchResult[]; employers: number; seconds: number }

export function dataChecks(db: VersionsDb, config: ScorecardConfig = loadScorecardConfig(), options: Batch3Options = {}): Batch3Pass {
  const started = Date.now()
  const now = options.now ?? Date.now()
  const hasLegal = (db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>).some((c) => c.name === 'legal_check_at')
  const left = unloadedEmployerKeys()   // not loaded: another pipeline version (UnloadedEmployers.ts)
  const keys = (db.prepare("SELECT employer_key FROM scraped_employer_cache WHERE scorecard_json != ''").all() as Array<{ employer_key: string }>).map((r) => r.employer_key).filter((k) => !left.has(k))
  const one = db.prepare(`SELECT employer_key, name, scorecard_json, ai_summary, ai_red_flag_summary, ai_impact_summary, employee_qol_summary, ai_score, ai_impact_score,
      employee_qol_score, updated_at_ms${hasLegal ? ', legal_check_at' : ''} FROM scraped_employer_cache WHERE employer_key = ?`)
  const index = openIndex(options.indexFile === undefined ? SEARCH_INDEX_FILE : options.indexFile)
  const inIndex = index?.prepare('SELECT name FROM employers WHERE employer_key = ?')
  const aliasIn = index?.prepare('SELECT 1 AS x FROM jobs WHERE employer_alias_key = ? LIMIT 1')
  const ladders = medalLadders(config)
  const scanner = medalScanner(ladders, config)
  const failing: Record<string, Failing> = { reproduce: [], orphan: [], index: [], dates: [], shown: [], numbers: [] }
  const numericAsked = new Map<string, Set<string>>()
  for (const l of ladders) if ((NUMERIC_MEDALS as readonly string[]).includes(l.key)) numericAsked.set(l.type, (numericAsked.get(l.type) ?? new Set()).add(l.key))
  const named: Array<{ key: string; name: string }> = []
  const summaryRows: Array<{ key: string; summaries: Record<string, unknown> }> = []
  const artefacts: Array<[string, string, string]> = []
  let unscorable = 0
  try {
    for (const key of keys) {
      const row = one.get(key) as Row | undefined
      if (!row) continue
      let card: any
      try {
        card = JSON.parse(row.scorecard_json)
      } catch {
        failing.dates.push([key, 'scorecard_json does not parse'])
        continue
      }
      named.push({ key, name: row.name })
      artefacts.push(['scorecard', key, row.name])
      // 18: today's configuration on the stored answers gives the stored scores.
      const scores = card.scores ?? {}
      if (!options.skipRescore) {
        try {
          const again = scoreScorecard(config, card.answers as ScorecardAnswers)
          const diffs = (['audit', 'impact', 'qualityOfLife', 'overall'] as const).filter((f) => !(Math.abs(Number(again[f]) - Number(scores[f])) < 1e-6))
          if (diffs.length > 0) failing.reproduce.push([key, diffs.map((f) => `${f} stored ${Number(scores[f]).toFixed(2)} now ${Number(again[f]).toFixed(2)}`).join('; ')])
        } catch (error) {
          unscorable++
          failing.reproduce.push([key, `scoring threw: ${String(error).slice(0, 60)}`])
        }
      }
      // 23 and 25: the employer is still in the search index, and is the same employer there.
      if (index && inIndex) {
        const hit = inIndex.get(key) as { name?: string } | undefined
        if (!hit) {
          if (!aliasIn?.get(key)) failing.orphan.push([key, `no jobs in the search index (${row.name})`])
        } else if (String(hit.name ?? '').trim().toLowerCase() !== key) failing.index.push([key, `index employer is named "${hit.name}"`])
      }
      // 28: no zero or future timestamps.
      const dates: string[] = []
      const saved = Number(card.savedAtMs)
      if (!(saved > 0)) dates.push('savedAtMs is zero or missing')
      else if (saved > now + DAY_MS) dates.push(`savedAtMs ${new Date(saved).toISOString()} is in the future`)
      if (row.updated_at_ms > now + DAY_MS) dates.push(`updated_at_ms ${new Date(row.updated_at_ms).toISOString()} is in the future`)
      if (hasLegal && Number(row.legal_check_at) > now + DAY_MS) dates.push(`legal_check_at ${new Date(Number(row.legal_check_at)).toISOString()} is in the future`)
      if (hasLegal && Number(row.legal_check_at) < 0) dates.push('legal_check_at is negative')
      if (dates.length > 0) failing.dates.push([key, dates.join('; ')])
      // M11: the score columns shown on the employer are the scorecard's.
      const shown: string[] = []
      for (const [field, column, label] of [['audit', row.ai_score, 'ai_score'], ['impact', row.ai_impact_score, 'ai_impact_score'], ['qualityOfLife', row.employee_qol_score, 'employee_qol_score']] as const) {
        const v = Number(scores[field])
        if (!Number.isFinite(v) || v < 0 || v > 100) shown.push(`${field} ${scores[field]} outside 0-100`)
        else if (Math.round(v) !== Math.round(Number(column))) shown.push(`${label} ${column} but scorecard ${field} ${v.toFixed(2)}`)
      }
      if (!Number.isFinite(Number(scores.overall))) shown.push('overall is not a number')
      if (shown.length > 0) failing.shown.push([key, shown.join('; ')])
      // M4, M5, M9, M10: the answers, merged with the hand overlay as the scorer reads them.
      const merged = withHandAnswers(config, key, { answers: card.answers, sources: card.sources, savedAtMs: card.savedAtMs })
      const wantNumbers = [...(numericAsked.get(String(merged.answers?.impact?.organisation_type ?? '')) ?? [])]
      const noNumber = wantNumbers.filter((q) => !Object.prototype.hasOwnProperty.call(merged.answers?.impact ?? {}, `${q}_number`))
      if (noNumber.length > 0) failing.numbers.push([key, `no ${noNumber.map((q) => `${q}_number`).join(', ')}`])
      scanner.add({ key, answers: merged.answers, sources: merged.sources ?? [], passages: card.passages, summaries: [row.ai_summary, row.ai_red_flag_summary, row.ai_impact_summary, row.employee_qol_summary] })
      summaryRows.push({ key, summaries: { ai_summary: row.ai_summary, ai_red_flag_summary: row.ai_red_flag_summary, ai_impact_summary: row.ai_impact_summary, employee_qol_summary: row.employee_qol_summary } })
    }
    if (index) {
      const test = index.prepare("SELECT employer_key, name FROM employers WHERE lower(name) LIKE '%test%' OR lower(name) LIKE '%lorem%' OR lower(name) LIKE '%dummy%' OR lower(name) LIKE '%fixture%'").all() as Array<{ employer_key: string; name: string }>
      for (const t of test) artefacts.push(['search index', t.employer_key, t.name])
    }
  } finally {
    index?.close()
  }
  const employers = named.length
  const results: BatchResult[] = []
  results.push(options.skipRescore ? verdict('18 scores reproduce', [], 'skipped', '', '') : verdict('18 scores reproduce', failing.reproduce,
    `${employers} stored scorecards: every stored score is what today's configuration computes from the stored answers.`,
    `${failing.reproduce.length} of ${employers} stored scorecards do not reproduce their stored scores from their stored answers with the current configuration${unscorable ? ` (${unscorable} threw)` : ''}.`,
    'the start re-score does it: npm run scoring-versions -- apply (the coordinator\'s apply --watch); a score that still differs means the answers are scored by code that changed without a version'))
  results.push(nameClashCheck(named))
  results.push(verdict('23 no orphan scorecards', failing.orphan, index ? `all ${employers} scorecards' employers still have jobs in the search index.` : 'no search index here: skipped.',
    `${failing.orphan.length} of ${employers} scorecards belong to an employer with no jobs left in the search index (renamed or gone).`,
    'a rename moved the jobs: move or drop the scorecard (python3 python/ai_batch.py discard / the rename sweep), or restore the employer\'s jobs; never sweep stale jobs from the index'))
  results.push(testArtefactCheck(artefacts))
  results.push(verdict('25 search index = scorecards', failing.index, index ? `every scored employer in the search index has the scorecard's own name key (score and hide state follow the name).` : 'no search index here: skipped.',
    `${failing.index.length} scored employers appear in the search index under a different name key, so their score or hide state would not follow them.`,
    'rebuild the index rows for the employer (search-index:build) or rename the scorecard\'s key; the live hide rules look employers up by trim().toLowerCase() of the job\'s company'))
  results.push(verdict('28 no impossible dates', failing.dates, `no zero or future timestamp on ${employers} answers, employer records or legal checks.`,
    `${failing.dates.length} of ${employers} scorecards carry a zero, future or unreadable timestamp.`,
    'a future savedAtMs: re-apply the answer (ai_batch.py reapply --keys KEY); a bad legal_check_at: python3 python/legal_check.py export, then stamp'))
  results.push(numbersLineUpData(failing.shown, employers))
  results.push(...answerChecks(scanner.result, employers))
  results.push(summaryFlagResult(summaryRows))
  results.push(verdict('N2 number field beside numeric medals', failing.numbers, `every employer holds a <question>_number field (a figure or null) for each numeric medal it is asked (${NUMERIC_MEDALS.join(', ')}).`,
    `${failing.numbers.length} of ${employers} employers lack the number field of a numeric medal they are asked (${NUMERIC_MEDALS.join(', ')}).`,
    'python3 python/medal_numbers.py backfill --apply (adds the figure from the medal\'s fact or the helped count, else null, to the hand-answers overlay); hand_score add must write the field'))
  return { results, employers, seconds: (Date.now() - started) / 1000 }
}

// ── the python side's result file ──────────────────────────────────────────────────────────────────────────────────────
const PYTHON_FIX = 'python3 python/guardrails_batch3.py (writes server/cache/guardrails_batch3.json); each failing check prints its own fix'

export function batch3PythonChecks(file = path.resolve(process.cwd(), 'cache', 'guardrails_batch3.json'), now = Date.now()): GuardrailCheck[] {
  let data: { writtenAt?: string; checks?: Array<{ key?: string; name?: string; ok?: boolean; summary?: string; lines?: string[]; fix?: string }> }
  try {
    data = JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    return [{ name: 'batch 3 python checks', ok: false, summary: `${path.basename(file)} is missing or unreadable: the version-history, release-note and ledger-date checks have not run.`, lines: [], fix: PYTHON_FIX }]
  }
  const age = now - Date.parse(String(data.writtenAt ?? ''))
  const maxHours = pythonCheckMaxAgeHours()
  if (!Number.isFinite(age) || age > maxHours * 3_600_000) {
    return [{ name: 'batch 3 python checks', ok: false, summary: `${path.basename(file)} was written ${Number.isFinite(age) ? `${(age / 3_600_000).toFixed(1)} hours ago` : 'at an unknown time'} (over ${maxHours} hours): run the checks again.`, lines: [], fix: PYTHON_FIX }]
  }
  const checks = Array.isArray(data.checks) ? data.checks : []
  if (checks.length === 0) return [{ name: 'batch 3 python checks', ok: false, summary: `${path.basename(file)} holds no checks.`, lines: [], fix: PYTHON_FIX }]
  return checks.map((c) => ({
    name: String(c.name ?? c.key ?? 'python check'), ok: c.ok === true, summary: `${String(c.summary ?? '')} (python, ${data.writtenAt})`,
    lines: Array.isArray(c.lines) ? c.lines.map(String) : [],
    ...(c.ok === true ? {} : { fix: String(c.fix ?? PYTHON_FIX) }),
  }))
}

/** N3 (SummaryFlags.ts): the summary yellow flags over the stored employers, live. A warning: always ok, never stops anything. */
export function summaryFlagResult(rows: Array<{ key: string; summaries: Record<string, unknown> }>): BatchResult {
  const scan = scanSummaries(rows, loadSummaryTerms())
  const parts = Object.entries(scan.byCategory).map(([k, n]) => `${k} ${n}`).join(', ')
  const distinctTerms = new Set(scan.flags.map((f) => f.term)).size
  const version = loadSummaryTerms().version
  return {
    check: {
      name: 'N3 summary flags (server scan)', ok: true,
      summary: `${scan.flags.length > 0 ? 'YELLOW: ' : ''}${scan.flags.length} yellow flags in ${scan.employers} employers; ${scan.ownVoice} in our own voice${parts ? ` by ${parts}` : ''}; ${distinctTerms} distinct terms (terms version ${version}).`,
      lines: scan.flags.filter((f) => f.own).slice(0, 8).map((f) => `OWN VOICE ${f.key} | ${f.section} | ${f.term} | ${f.sentence.slice(0, 160)}`),
      fix: 'python3 python/summary_flags.py (lists every flag; the terms are in server/data/summary_flag_terms.json)',
    },
    failing: [],
  }
}

// ── yellow flags (N1 number scan, N3 summary terms): warnings, never failures ──────────────────────────────────────────────
export const YELLOW_FILES = { numbers: 'number_scan.json', summaries: 'summary_flags.json' }
export const YELLOW_MAX_AGE_MS = 7 * 24 * 3_600_000
interface YellowFile { writtenAt?: string; flags?: number; looked?: number; employers?: number; byKind?: Record<string, number>; byField?: Record<string, number>; byCategory?: Record<string, number>; ownVoice?: number }

/** The yellow-flag checks from the Python scanners' result files (python/number_scan.py, python/summary_flags.py): ok always, the count in the summary. */
export function yellowFlagChecks(dir = path.resolve(process.cwd(), 'cache'), now = Date.now()): GuardrailCheck[] {
  const out: GuardrailCheck[] = []
  for (const [name, file, fix] of [['N1 number scan', YELLOW_FILES.numbers, 'python3 python/number_scan.py'], ['N3 summary flags', YELLOW_FILES.summaries, 'python3 python/summary_flags.py']] as const) {
    let data: YellowFile | null = null
    try {
      data = JSON.parse(readFileSync(path.join(dir, file), 'utf8')) as YellowFile
    } catch { /* not run yet */ }
    if (!data) { out.push({ name, ok: true, summary: `YELLOW: not run yet (${file} is missing).`, lines: [], fix }); continue }
    const age = now - Date.parse(String(data.writtenAt ?? ''))
    const stale = !Number.isFinite(age) || age > YELLOW_MAX_AGE_MS
    const parts = Object.entries(data.byKind ?? data.byCategory ?? {}).map(([k, n]) => `${k} ${n}`).join(', ')
    out.push({
      name, ok: true,
      summary: `${(data.flags ?? 0) > 0 ? 'YELLOW: ' : ''}${data.flags ?? 0} yellow flags${data.ownVoice !== undefined ? ` (${data.ownVoice} in our own voice)` : ''}${parts ? ` by ${parts}` : ''}${stale ? ` (scan is ${Number.isFinite(age) ? `${Math.round(age / 86_400_000)} days` : 'of unknown age'} old: run it again)` : ''}.`,
      lines: Object.entries(data.byField ?? {}).slice(0, 8).map(([k, n]) => `${n} ${k}`),
      fix,
    })
  }
  return out
}

/** One log line for the dev start: the yellow-flag counts. */
export function yellowFlagLog(dir?: string): string {
  return yellowFlagChecks(dir).map((c) => `${c.name}: ${c.summary}`).join(' | ')
}

// ── registration ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** The last run's results with their failing keys (the CLI writes them to python/experiments/guardrails_batch3/out/<check>.tsv). */
export const lastResults: { config: BatchResult[]; data: BatchResult[]; seconds: number } = { config: [], data: [], seconds: 0 }

let override: GuardrailCheck[] | undefined
/** For tests: these checks in place of the real ones (undefined: the real ones again). */
export function setBatch3ChecksForTesting(checks: GuardrailCheck[] | undefined): void {
  override = checks
  scanCache = null
}

let configCache: { config: ScorecardConfig; results: BatchResult[] } | null = null
export function configChecks(config: ScorecardConfig = loadScorecardConfig()): BatchResult[] {
  if (configCache && configCache.config === config) return configCache.results
  const results = [...configMedalChecks(config), configInvariantsCheck(config), fileSchemasCheck(), diskFloorCheck()]
  configCache = { config, results }
  return results
}

const SCAN_TTL_MS = 10 * 60_000
let scanCache: { db: VersionsDb; at: number; pass: Batch3Pass } | null = null

/** The checks `guardrailReport` appends: configuration and medal purity (cached per loaded configuration), the stored-scorecard pass (cached ten minutes), the python result file. */
export function batch3Checks(db: VersionsDb, config: ScorecardConfig = loadScorecardConfig(), options: Batch3Options & { pythonFile?: string; fresh?: boolean } = {}): GuardrailCheck[] {
  if (override) return override
  const configResults = configChecks(config)
  // The disk and compliance checks are cheap and always fresh.
  const disk = diskFloorCheck()
  const compliance = complianceCheck(db)
  if (!scanCache || scanCache.db !== db || options.fresh || Date.now() - scanCache.at > SCAN_TTL_MS) scanCache = { db, at: Date.now(), pass: dataChecks(db, config, options) }
  lastResults.config = [...configResults.filter((r) => !r.check.name.startsWith('29')), disk, compliance]
  lastResults.data = scanCache.pass.results
  lastResults.seconds = scanCache.pass.seconds
  return [...lastResults.config.map((r) => r.check), ...scanCache.pass.results.map((r) => r.check), ...batch3PythonChecks(options.pythonFile), ...yellowFlagChecks()]
}

/**
 * index.ts, before the server listens: on the release server the configuration-level checks (medal purity M1-M3, M6-M8, M11 static, M12,
 * 19, 20) must hold; a failure prints the report and exits 1 (the legal double check's pattern). Dev runs them in guardrailReport instead.
 */
export function refuseLaunchOnConfigFailure(exit: (code: number) => never | void = (code) => process.exit(code), options: { production?: boolean; config?: ScorecardConfig } = {}): BatchResult[] | null {
  if (!(options.production ?? isProduction())) return null
  const results = configChecks(options.config).filter((r) => !r.check.name.startsWith('29'))
  const failed = results.filter((r) => !r.check.ok)
  if (failed.length === 0) {
    console.log(`[Guardrails] release gate: ${results.length} configuration and medal-purity checks hold.`)
    return results
  }
  for (const r of failed) {
    console.error(`[Guardrails] FAIL ${r.check.name}: ${r.check.summary}`)
    for (const line of r.check.lines) console.error(`    ${line}`)
    if (r.check.fix) console.error(`    to fix: ${r.check.fix}`)
  }
  console.error('[Guardrails] The release server does not launch (the owner, 2026-10-25: medal purity and live-config invariants; guardrails.md, Batch 3).')
  exit(1)
  return results
}

export { topExamples }
export type { StoredAnswer }
