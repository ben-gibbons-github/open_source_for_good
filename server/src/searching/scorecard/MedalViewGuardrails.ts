/**
 * Batch 4 of the guardrails (2026-10-25, the owner: "we show the highest impact medals at the top of the medal view" and "we show
 * all the medals. None are hidden from the user or from any agents"). Three checks, registered in DevGuardrails.guardrailReport:
 *
 *   1. medal order: a sample of the stored employers' trays is in the medal view's order (MedalOrder.ts): earned medals first,
 *      then the points, the ladder's top points, the label.
 *   2. medals shown (tray): for every organisation type, the tray the user sees lists every medal question of each score and
 *      every asked type question (and `care_owners` for a care or education provider), with every level of its medal questions;
 *      only the pinned hidden levels are missing (MedalVisibility.ts, KNOWN_HIDDEN_LEVELS).
 *   3. medals shown (agents): what each type's agent list shows (python/medal_visibility.py writes server/cache/
 *      medal_visibility.json from `hand_score.py kinds`'s own code) holds every medal question the type is asked, and
 *      the known agent gaps are exactly the pinned ones (KNOWN_AGENT_GAPS). A stale file (the configuration changed since it
 *      was written) fails until the python script runs again.
 *
 * The owner's decisions on hidden medals are not made here: the pinned lists are reported as known gaps (guardrails.md).
 */
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { loadScorecardConfig, scorecardMatrix, SCORE_NAMES, type ScorecardConfig } from './CompanyScorecard.js'
import { firstMisordered } from './MedalOrder.js'
import { expectedAgentKeys, KNOWN_AGENT_GAPS, KNOWN_HIDDEN_LEVELS, listedTypes, NEVER_TYPED, medalKeysOf, sampleAnswersAll, trayGaps, unpinnedHiddenLevels, CARE_OWNERS_KEY, isCareType } from './MedalVisibility.js'
import { getTypeQuestions, type TypeQuestions } from './ScoreLayer.js'
import type { GuardrailCheck, StoredAnswer } from './DevGuardrails.js'

/** How many stored trays the order check samples (the whole set takes minutes at dev start). */
export const ORDER_SAMPLE = 40
const EXAMPLES = 20
const FIX_TRAY = 'a hidden medal is shown again (scorecard.json hiddenLevels, or the question\'s own rule); a new hiding is decided by the owner (guardrails.md, batch 4)'
const FIX_AGENTS = 'python3 python/medal_visibility.py (writes server/cache/medal_visibility.json from the agents\' own lists; then restart the dev server)'
const FIX_ORDER = 'the server sorts every tray in MedalOrder.ts: a tray out of order means the sort was bypassed; client/src/scoreMatrixOrder.ts is its client copy'

/** A sample of `count` stored answers, spread evenly over the keys in order (deterministic). */
export function sampleStored(stored: readonly StoredAnswer[], count = ORDER_SAMPLE): StoredAnswer[] {
  const sorted = [...stored].sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
  if (sorted.length <= count) return sorted
  const step = sorted.length / count
  return Array.from({ length: count }, (_, i) => sorted[Math.floor(i * step)])
}

/** Check 1: the sampled trays are in the medal view's order. */
export function medalOrderCheck(stored: readonly StoredAnswer[], config: ScorecardConfig): GuardrailCheck {
  const sample = sampleStored(stored)
  const misordered: string[] = []
  for (const employer of sample) {
    const matrix = scorecardMatrix(config, employer.answers)
    for (const score of SCORE_NAMES) {
      const pair = firstMisordered(matrix[score].rows)
      if (pair) misordered.push(`${employer.key} ${score}: ${pair[0].key} before ${pair[1].key}`)
    }
  }
  return {
    name: 'medal order',
    ok: misordered.length === 0,
    summary: misordered.length === 0
      ? `${sample.length} of ${stored.length} stored trays sampled, every score's medals in the order (earned first, then points).`
      : `${misordered.length} tray order(s) wrong in ${sample.length} sampled trays.`,
    lines: misordered.slice(0, EXAMPLES),
    fix: FIX_ORDER,
  }
}

/** Check 2: every type's tray lists its medal questions, asked type questions and every level (the live configuration). */
export function trayShownCheck(config: ScorecardConfig, typeQuestions: TypeQuestions | null = getTypeQuestions()): GuardrailCheck {
  const problems: string[] = []
  const types = listedTypes(typeQuestions)
  for (const type of types) {
    const gaps = trayGaps(config, type, sampleAnswersAll(type), typeQuestions)
    for (const line of [...gaps.missing, ...gaps.levels]) problems.push(`${type}: ${line}`)
  }
  const hidden = unpinnedHiddenLevels(config)
  for (const line of hidden) problems.push(`hidden from the tray: ${line}`)
  const pinned = Object.entries(KNOWN_HIDDEN_LEVELS).map(([key, levels]) => `${key}: ${levels.join(', ')}`)
  return {
    name: 'medals shown (tray)',
    ok: problems.length === 0,
    summary: problems.length === 0
      ? `${types.length} organisation types: every medal question and asked type question is in the tray with every level; pinned hidden levels (decision for the owner): ${pinned.join('; ') || 'none'}.`
      : `${problems.length} medal(s) missing from a tray or hidden without a pin.`,
    lines: problems.slice(0, EXAMPLES),
    fix: FIX_TRAY,
  }
}

/** The agents' file as python writes it (python/medal_visibility.py). */
export interface AgentVisibilityFile {
  writtenAt?: string
  inputs?: { medal_keys?: Record<string, string[]>; types?: Record<string, string[]>; care_types?: string[] }
  gaps?: string[]
  agent?: Record<string, string[]>
}

/** What the live configuration says the agents' file must hold (the inputs python reads). */
export function agentInputs(config: ScorecardConfig, typeQuestions: TypeQuestions | null = getTypeQuestions()): Required<AgentVisibilityFile>['inputs'] {
  const medal_keys = Object.fromEntries(SCORE_NAMES.map((score) => [score, [...medalKeysOf(config, score)].sort()]))
  const types = Object.fromEntries(listedTypes(typeQuestions).map((type) => [type, [...(typeQuestions?.types[type]?.questions ?? [])].sort()]))
  const care_types = [...(config.layer?.overall.careTypes ?? [])].sort()
  return { medal_keys, types, care_types }
}

/** Check 3: the agents' lists show every medal question each type is asked, and the known gaps are the pinned ones. */
export function agentShownCheck(config: ScorecardConfig, file: AgentVisibilityFile | null, typeQuestions: TypeQuestions | null = getTypeQuestions()): GuardrailCheck {
  const name = 'medals shown (agents)'
  if (!file || !file.agent) {
    return { name, ok: false, summary: 'server/cache/medal_visibility.json is missing or unreadable: the agents\' lists have not been checked.', lines: [], fix: FIX_AGENTS }
  }
  const live = agentInputs(config, typeQuestions)
  const stale = canonical(file.inputs ?? {}) !== canonical(live)
  if (stale) {
    return { name, ok: false, summary: 'medal_visibility.json was written for another configuration (a medal question, type or care type changed): run the script again.', lines: [], fix: FIX_AGENTS }
  }
  const problems: string[] = []
  const gaps = [...(file.gaps ?? [])].sort()
  const pinned = [...KNOWN_AGENT_GAPS].sort()
  if (canonical(gaps) !== canonical(pinned)) problems.push(`agent gaps are ${gaps.join(', ') || 'none'}; pinned ${pinned.join(', ')}`)
  for (const type of listedTypes(typeQuestions).filter((t) => !(NEVER_TYPED as readonly string[]).includes(t))) {
    const shown = new Set(file.agent[type] ?? [])
    for (const key of expectedAgentKeys(config, type, typeQuestions)) {
      if (!shown.has(key)) problems.push(`${type}: agents are not shown ${key}`)
    }
    if (isCareType(config, type) && !shown.has(CARE_OWNERS_KEY)) problems.push(`${type}: agents are not shown ${CARE_OWNERS_KEY}`)
  }
  return {
    name,
    ok: problems.length === 0,
    summary: problems.length === 0
      ? `${listedTypes(typeQuestions).length} types: every agent list shows every medal question the type is asked; known gaps (decision for the owner): ${pinned.join(', ')}.`
      : `${problems.length} medal question(s) missing from an agent's list.`,
    lines: problems.slice(0, EXAMPLES),
    fix: FIX_AGENTS,
  }
}

/** A JSON text with every object's keys sorted, so two equal values compare equal whatever order they were written in. */
export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical((value as Record<string, unknown>)[key])}`).join(',')}}`
  }
  return JSON.stringify(value)
}

/** Reads the agents' file the python script writes (server/cache/medal_visibility.json by default). */
export function readAgentFile(file = path.resolve(process.cwd(), 'cache', 'medal_visibility.json')): AgentVisibilityFile | null {
  try {
    return JSON.parse(readFileSync(file, 'utf8')) as AgentVisibilityFile
  } catch {
    return null
  }
}

/** All three checks, as guardrailReport runs them. */
export function medalViewChecks(stored: readonly StoredAnswer[], config: ScorecardConfig = loadScorecardConfig(), agentFile: AgentVisibilityFile | null = readAgentFile()): GuardrailCheck[] {
  return [medalOrderCheck(stored, config), trayShownCheck(config), agentShownCheck(config, agentFile)]
}
