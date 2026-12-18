import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { scorecardConfigDir } from './CompanyScorecard.js'
import { listEmployerScorecardKeys, scorecardGeneration } from './EmployerScorecardStore.js'

// The category balance, a layer on top of the scores visitors see (9.107.0; the owner, 2026-10-22: "re-balance scores across
// positive impact categories. So on average, things like healthcare, medical tech, climate, child protection etc all have
// roughly the same score distributions"; 2026-10-23: "make it a layer applied on top of scores just like how we re-balance
// scores when they go to the server. Calculate score alignment for our goal on the pre-balance scores, not post balance").
//
// prompts/company_ai_v8/category_balance.json (python/category_balance.py fit) holds one number of Impact points per
// organisation type of the site's impact categories (scorecard.json typeCategories), n / (n + k) x (the median Impact of
// every impact employer - the type's median), and one per category for the impact businesses its purpose rules let in (a
// manufacturer of clean products, public-good software, public-interest media, green or affordable building, a public health
// plan); never below 0 in Climate (the owner, 2026-10-23: the balance never pulls climate down). The same for every employer
// of a type or a purpose category, whoever wrote its answer; a business with an ordinary purpose has none.
//
// Like the display layer (DisplayLayer.ts) it is applied where scores are shown and ranked: the tiles and rankings
// (getEffectiveUnifiedCompanyAiScores), the impact badge's bar and the site's category lists, and the tray's shown final (a last
// "Balanced across impact categories" step). Stored scorecard scores, the live floor, the scoring lock, the refits and every
// agreement measure read the scores without it. Off with CATEGORY_BALANCE=false (or off).

export const CLIMATE_CATEGORY = 'Climate, Energy & Animal Welfare'

/** A purpose rule: an employer of `type` whose `field` holds one of `levels` joins `category` (null: none, 9.108.1); `climate: 'required'` only with
 *  a climate_solutions medal, `'moves'` into Climate with one. The first rule that matches counts. */
export interface PurposeRule { type: string; field: string; levels: string[]; category: string | null; climate?: 'required' | 'moves' }

export interface CategoryBalance {
  about?: string
  /** The common median Impact of impact employers the types and purpose categories are moved to. */
  target: number
  k: number
  types: Record<string, { points: number; n?: number; median?: number; categories?: string[] }>
  purposeRules?: PurposeRule[]
  purposeCategories?: Record<string, { points: number; n?: number; median?: number }>
}

const NO_MEDAL = new Set(['', 'none_found', 'none', 'unknown', '~absent', 'n/a', 'not_shown', 'null', 'undefined'])
const levelOf = (value: unknown): string => String((value && typeof value === 'object' ? (value as { level?: unknown }).level : value) ?? '')

type ImpactAnswers = Record<string, unknown> | null | undefined

/** The category (its label) an impact business joins by its purpose answer, or null (python: category_balance.purpose_category). */
export function purposeCategory(rules: readonly PurposeRule[] | undefined, impact: ImpactAnswers): string | null {
  if (!rules || !impact) return null
  const climate = !NO_MEDAL.has(levelOf(impact.climate_solutions))
  for (const rule of rules) {
    if (impact.organisation_type !== rule.type || !rule.levels.includes(levelOf(impact[rule.field]))) continue
    if (rule.climate === 'required' && !climate) continue
    return rule.climate === 'moves' && climate ? CLIMATE_CATEGORY : rule.category
  }
  return null
}

let loaded: CategoryBalance | null | undefined

export function isCategoryBalanceEnabled(): boolean {
  const flag = process.env.CATEGORY_BALANCE?.trim().toLowerCase()
  return flag !== 'false' && flag !== 'off'
}

/** The fitted balance (category_balance.json), or null when there is none. */
export function categoryBalance(): CategoryBalance | null {
  if (loaded !== undefined) return loaded
  try {
    const file = path.join(scorecardConfigDir(), 'category_balance.json')
    loaded = existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as CategoryBalance) : null
  } catch {
    loaded = null
  }
  return loaded
}

/** What an employer's answers get from the balance: its type's points, else its purpose category's (and which), else 0. */
export function balanceFor(impact: ImpactAnswers, balance: CategoryBalance | null = categoryBalance()): { points: number; type: string; category: string | null } {
  const type = String(impact?.organisation_type ?? '')
  if (!balance) return { points: 0, type, category: null }
  const own = balance.types[type]
  if (own) return { points: own.points, type, category: null }
  const category = purposeCategory(balance.purposeRules, impact)
  return { points: category ? balance.purposeCategories?.[category]?.points ?? 0 : 0, type, category }
}

/** The tray's words for the balance's step. */
export function categoryBalanceNote(plural: string, points: number, target: number, category: string | null): string {
  const sign = points > 0 ? '+' : '-'
  const who = category ? `every one of the ${plural} whose checked purpose puts it in ${category}` : `every one of the ${plural}`
  return `Balanced across impact categories: ${sign}${Math.abs(points).toFixed(1)} for ${who}, which moves their median Impact to `
    + `${target.toFixed(1)}, the median of all employers in the site's impact categories, so each category scores alike on average `
    + '(Climate is never lowered)'
}

// ── Each stored employer's points, for the tiles and rankings (read like EmployerImpactCategoryStore's type index) ─────────
let byEmployer: Map<string, number> | null = null
let builtAt = 0
let builtGeneration = -1

function pointsByEmployer(): Map<string, number> {
  const now = Date.now()
  if (byEmployer && (builtGeneration === scorecardGeneration() || now - builtAt < 30_000)) return byEmployer
  const map = new Map<string, number>()
  const balance = categoryBalance()
  try {
    if (balance) {
      listEmployerScorecardKeys()   // its columns and index exist
      const db = getCacheDb()
      const typed = db.prepare(`SELECT employer_key AS key, json_extract(scorecard_json, '$.answers.impact.organisation_type') AS type
        FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ key: string; type: unknown }>
      for (const row of typed) {
        const points = typeof row.type === 'string' ? balance.types[row.type]?.points : undefined
        if (points) map.set(String(row.key).trim().toLowerCase(), points)
      }
      for (const row of purposeRows(balance)) {
        const key = String(row.key).trim().toLowerCase()
        if (map.has(key)) continue
        const { points } = balanceFor(row.impact, balance)
        if (points) map.set(key, points)
      }
    }
  } catch (error) {
    console.warn('[CategoryBalanceLayer] Reading the stored types failed:', error)
  }
  byEmployer = map
  builtAt = now
  builtGeneration = scorecardGeneration()
  return map
}

/** Stored scorecards of the purpose rules' types, with the answers the rules read (only those rows' JSON is read). */
export function purposeRows(balance: CategoryBalance | null = categoryBalance()): Array<{ key: string; promptVersion: string; impact: Record<string, unknown>; scores: { audit: unknown; impact: unknown; qualityOfLife: unknown } }> {
  const rules = balance?.purposeRules ?? []
  if (rules.length === 0) return []
  const safe = (name: string) => /^[a-z_]+$/.test(name)
  const fields = [...new Set(['climate_solutions', ...rules.map((rule) => rule.field)])].filter(safe)
  const types = [...new Set(rules.map((rule) => rule.type))].filter(safe)
  const rows = getCacheDb().prepare(`SELECT employer_key AS key,
      json_extract(scorecard_json, '$.answers.impact.organisation_type') AS organisation_type,
      json_extract(scorecard_json, '$.scores.audit') AS audit, json_extract(scorecard_json, '$.scores.impact') AS impact,
      json_extract(scorecard_json, '$.scores.qualityOfLife') AS qualityOfLife, json_extract(scorecard_json, '$.promptVersion') AS promptVersion,
      ${fields.map((field) => `json_extract(scorecard_json, '$.answers.impact.${field}') AS ${field}`).join(', ')}
    FROM scraped_employer_cache WHERE scorecard_json != ''
      AND json_extract(scorecard_json, '$.answers.impact.organisation_type') IN (${types.map(() => '?').join(', ')})`).all(...types) as Array<Record<string, unknown>>
  return rows.map((row) => ({
    key: String(row.key),
    promptVersion: String(row.promptVersion ?? ''),
    impact: { organisation_type: row.organisation_type, ...Object.fromEntries(fields.map((field) => [field, row[field]])) },
    scores: { audit: row.audit, impact: row.impact, qualityOfLife: row.qualityOfLife },
  }))
}

/** An employer's balance points (0 when the layer is off or it has none). */
export function balancePointsOf(employerName: unknown): number {
  if (!isCategoryBalanceEnabled()) return 0
  const key = String(employerName ?? '').trim().toLowerCase()
  return key ? pointsByEmployer().get(key) ?? 0 : 0
}

/** The Impact visitors see: the stored (pre-balance) Impact with the employer's balance points, within 0-100. */
export function balancedImpact(employerName: unknown, impact: number): number {
  const points = balancePointsOf(employerName)
  return points === 0 || !(impact > 0) ? impact : Math.max(0, Math.min(100, impact + points))
}

/** For tests: the file and the per-employer points given (undefined reads them again). */
export function resetCategoryBalanceForTesting(file?: CategoryBalance | null, points?: Map<string, number>): void {
  loaded = file === undefined ? undefined : file
  byEmployer = points ?? null
  builtAt = points ? Date.now() + 1e12 : 0
}
