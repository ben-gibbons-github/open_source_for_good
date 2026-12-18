import { aiInputAllowed } from '../scraping/core/pageSignals/AiInput.js'
import { aboutEmployerExcerpt, domainsInText, employerWebsite } from '../scraping/core/employerContext/EmployerAbout.js'
import { getEmployerContext } from '../scraping/core/employerContext/EmployerContextStore.js'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { askGeminiNoSearch, askGeminiWithSearch, DEFAULT_GEMINI_MODEL, isGeminiCreditsExhausted } from '../llms/AskLLM.js'
import {
  isLlmBatchAsyncEnabled,
  queueAiBatchRequest,
  registerAiBatchTask,
} from '../llms/LlmBatchRequestStore.js'
import { registerAiBatchAnswerHandler, type AiBatchAnswer } from '../llms/AiBatchResults.js'
import { getCacheDb } from '../database/connection.js'
import { dropAiBatchRequestsOfOtherVersions } from '../llms/LlmBatchRequestStore.js'
import { citationPassages } from './scorecard/Citations.js'
import { cleanCitations, evidenceSources, gateAnswers, legalTextOf, loadScorecardConfig, readsAnswers, researchChecks, scorecardConfigDir, scoreScorecard, withExcerpts, type ScorecardAnswers } from './scorecard/CompanyScorecard.js'
import { getEmployerScorecard, listEmployerScorecardKeys, listScorecardWeightsVersions, saveEmployerScorecard, setScorecardWeightsVersion } from './scorecard/EmployerScorecardStore.js'
import { loadedWeightsVersion, stampAnswerVersions } from './scorecard/ScoringVersions.js'
import { siteBlocked } from './scorecard/ResearchSites.js'
import { withHandAnswers } from './scorecard/HandAnswers.js'
import { balancedImpact } from './scorecard/CategoryBalanceLayer.js'
import { displayScore } from './scorecard/DisplayLayer.js'
import { isWorkerBatchId, postedPayShare, ventureRound } from './scorecard/ScoreLayer.js'
import { jobTitleLine, loadResearchConfig, researchCompanyAiPrompt } from './scorecard/EmployerResearch.js'
import scrapedEmployerCache, { getOrCreateEmployer } from '../scraping/core/ScrapedEmployerCache.js'
import { isEmployerAiBackedOff, noteEmployerAiSuccess, noteEmployerAiUnidentified, noteEmployerAiUnusableAnswer } from './EmployerAiFailureBackoff.js'
import { identityHoldReason } from './scorecard/IdentityGate.js'
import { clearActiveOperation, setActiveOperation } from '../server/ServerActivityTracker.js'
import { meetsMinimumPromptVersion } from '../scraping/core/PromptVersionGate.js'
import { rubricGradeOf, rubricGradesActive } from './scorecard/RubricGrades.js'
import { isMiddlemanEmployer } from '../scraping/core/MiddlemanEmployers.js'

interface ParsedCompanyAiPayload {
  location_fallback: string
  audit: {
    companyQuality: number
    redFlags: number
    summary: string
  }
  impact: {
    impactScore: number
    impactSummary: string
  }
  qualityOfLife: {
    employeeQualityOfLifeScore: number
    employeeQualityOfLifeSummary: string
  }
}

export interface UnifiedCompanyAiResult {
  queuedForBatch: boolean
  error?: string
}

export interface UnifiedCompanyAiRunOptions {
  /** Ask the model again even when this exact prompt has a cached answer (debug re-roll). */
  bypassLlmCache?: boolean
  /** Try even if this employer's recent answers were unusable (see EmployerAiFailureBackoff). */
  ignoreFailureBackoff?: boolean
}

interface UnifiedScoreOffsets {
  audit: number
  impact: number
  qualityOfLife: number
}

const NO_SCORE_OFFSETS: UnifiedScoreOffsets = {
  audit: 0,
  impact: 0,
  qualityOfLife: 0,
}

export const UNIFIED_COMPANY_AI_SCORE_OFFSETS_BY_PROMPT_VERSION: Record<string, UnifiedScoreOffsets> = {
  '7.0': {
    audit: 2,
    impact: 5,
    qualityOfLife: 10,
  },
  // Scorecard scores are final as stored: ai_score is the audit, ai_red_flag_score the share its red flags took.
  '8.0': NO_SCORE_OFFSETS,
}

/**
 * Prompt versions scored by the employer scorecard (scorecard/CompanyScorecard.ts) rather than by the model's own
 * numbers. 8.0: fixed multiple-choice questions with cited answers, search-first evidence, Flash-Lite; live or batch.
 */
export const SCORECARD_PROMPT_VERSIONS = new Set(['8.0'])

export function isScorecardPromptVersion(version: unknown): boolean {
  return SCORECARD_PROMPT_VERSIONS.has(normalizePromptVersion(version))
}

/**
 * The prompt new company-AI answers are asked with: 8.0 (the scorecard) unless COMPANY_AI_PROMPT_VERSION=7.0 in
 * server/.env (3.8 Flash with Google Search). Both run live, or in batch with LLM_BATCH_ASYNC_ENABLED=true.
 */
export const UNIFIED_COMPANY_AI_PROMPT_VERSION = process.env.COMPANY_AI_PROMPT_VERSION?.trim() === '7.0' ? '7.0' : '8.0'
const USES_SCORECARD = SCORECARD_PROMPT_VERSIONS.has(UNIFIED_COMPANY_AI_PROMPT_VERSION)

const inFlightByEmployer = new Map<string, Promise<UnifiedCompanyAiResult>>()
const IS_PRODUCTION = process.env.NODE_ENV === 'production'
const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const COMPANY_AI_PROMPT_PATHS = [
  path.resolve(moduleDir, '../../prompts/unified_company_ai_prompt.txt'),
  path.resolve(moduleDir, '../prompts/unified_company_ai_prompt.txt'),
]

function loadCompanyAiPromptTemplate(): string {
  if (USES_SCORECARD) {
    // Prompt 8.0: exported with the scorecard by python/export_scorecard.py.
    return readFileSync(path.join(scorecardConfigDir(), 'prompt.txt'), 'utf8')
  }
  for (const promptPath of COMPANY_AI_PROMPT_PATHS) {
    try {
      return readFileSync(promptPath, 'utf8')
    } catch (error) {
      const code = error instanceof Error && 'code' in error ? error.code : undefined
      if (code !== 'ENOENT') {
        throw error
      }
    }
  }

  throw new Error(`Company AI prompt template not found. Checked: ${COMPANY_AI_PROMPT_PATHS.join(', ')}`)
}

const COMPANY_AI_PROMPT_TEMPLATE = loadCompanyAiPromptTemplate()
const COMPANY_AI_SYSTEM_INSTRUCTION =
  'You are a strict due-diligence and scoring assistant. Output JSON only.'
const REQUIRED_PROMPT_PLACEHOLDERS = ['{{COMPANY}}', '{{TITLE}}', '{{LOCATION}}', '{{SOURCE_URL}}', '{{SOURCE}}']
const OPTIONAL_PROMPT_PLACEHOLDERS = new Set(['{{TITLE}}', '{{DESCRIPTION}}', '{{EMPLOYER_CONTEXT}}'])

function logCompanyAiBlock(label: string, value: string): void {
  console.log(`[SearchCompanyAiUnified] ===== ${label} =====`)
  console.log(value)
  console.log(`[SearchCompanyAiUnified] ===== END ${label} =====`)
}

function listMissingRequiredPromptPlaceholders(template: string): string[] {
  return REQUIRED_PROMPT_PLACEHOLDERS.filter(
    (placeholder) => !OPTIONAL_PROMPT_PLACEHOLDERS.has(placeholder) && !template.includes(placeholder),
  )
}

function describeJobForLogs(job: ScrapedJob): string {
  return [
    `company=${String(job.company_name ?? '').trim() || '?'}`,
    `title=${String(job.name ?? '').trim() || '?'}`,
    `source=${String(job.source ?? '').trim() || '?'}`,
    `url=${String(job.source_url ?? '').trim() || '?'}`,
  ].join(', ')
}

function clampToPercent(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(100, Math.round(value)))
}

function normalizeCompanyName(value: string | undefined | null): string {
  return String(value ?? '').trim().toLowerCase()
}

function normalizePromptVersion(value: unknown): string {
  return String(value ?? '').trim() || '1.0'
}

function toFiniteNumber(value: unknown): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

export function getUnifiedScoreOffsets(promptVersion: unknown): UnifiedScoreOffsets {
  const normalized = normalizePromptVersion(promptVersion)
  return UNIFIED_COMPANY_AI_SCORE_OFFSETS_BY_PROMPT_VERSION[normalized] ?? NO_SCORE_OFFSETS
}

/**
 * The employer's scores as the site shows and ranks them: Org Health and QoL through the display layer (DisplayLayer.ts,
 * 2026-10-17) unless `raw`, which the index's score levels and anything that must match the underlying scores ask for.
 */
export function getEffectiveUnifiedCompanyAiScores(employer?: ScrapedEmployer | null, options: { raw?: boolean } = {}): {
  auditScore: number
  redFlagScore: number
  impactScore: number
  qualityOfLifeScore: number
  promptVersion: string
  offsets: UnifiedScoreOffsets
} {
  const promptVersion = normalizePromptVersion(employer?.promptVersion)
  const offsets = getUnifiedScoreOffsets(promptVersion)
  // 2026-11-05 (the owner): the rubric grade (RubricGrades.ts) replaces the medal-derived score where the employer has one: the
  // three numbers as graded, with no offset, display layer or category balance on top (the grade is the score). Org Health is `audit`.
  const rubric = rubricGradeOf(employer?.name)
  if (rubric) {
    return {
      auditScore: rubric.org,
      redFlagScore: clampToPercent(toFiniteNumber(employer?.ai_red_flag_score)),
      impactScore: rubric.impact,
      qualityOfLifeScore: rubric.qol,
      promptVersion,
      offsets: NO_SCORE_OFFSETS,
    }
  }
  // The owner, 2026-11-09: an employer with no rubric grade never outranks one with a grade. While the rubric is on, the medal-era numbers an ungraded
  // employer still stores are not scores: it is unscored (like an answer from a retired prompt) until it is graded.
  if (rubricGradesActive()) {
    return { auditScore: 0, redFlagScore: 0, impactScore: 0, qualityOfLifeScore: 0, promptVersion, offsets: NO_SCORE_OFFSETS }
  }
  // Answers from a prompt older than COMPANY_AI_MIN_PROMPT_VERSION count as no answers (PromptVersionGate.ts).
  if (!meetsMinimumPromptVersion(employer)) {
    return { auditScore: 0, redFlagScore: 0, impactScore: 0, qualityOfLifeScore: 0, promptVersion, offsets: NO_SCORE_OFFSETS }
  }

  const underlyingAudit = clampToPercent(toFiniteNumber(employer?.ai_score) + offsets.audit)
  const auditScore = options.raw ? underlyingAudit : displayScore('audit', underlyingAudit)
  const redFlagScore = clampToPercent(toFiniteNumber(employer?.ai_red_flag_score))
  const underlyingImpact = clampToPercent(toFiniteNumber(employer?.ai_impact_score) + offsets.impact)
  // 9.107.0: the category balance on top of the stored Impact, like the display layer (CategoryBalanceLayer.ts).
  const impactScore = options.raw ? underlyingImpact : balancedImpact(employer?.name, underlyingImpact)
  const underlyingQualityOfLife = clampToPercent(
    toFiniteNumber(employer?.employeeQualityOfLifeScore) + offsets.qualityOfLife,
  )
  const qualityOfLifeScore = options.raw ? underlyingQualityOfLife : displayScore('qualityOfLife', underlyingQualityOfLife)

  return {
    auditScore,
    redFlagScore,
    impactScore,
    qualityOfLifeScore,
    promptVersion,
    offsets,
  }
}

/** The three scores visitors see (the display layer on Org Health and QoL, the category balance on Impact). */
export interface UserFacingScores { audit: number; impact: number; qualityOfLife: number }

/**
 * The user-facing scores of stored numbers (a scorecard row's, before the display layer and the balance): the same
 * getEffectiveUnifiedCompanyAiScores as an employer's, given the row's employer name and prompt version (2026-10-26, the
 * owner: every surface shows the same scores). Used where only the stored row is at hand (EmployerImpactCategoryStore).
 */
export function userFacingScoresOf(
  name: string | null | undefined,
  promptVersion: unknown,
  scores: { audit: number; impact: number; qualityOfLife: number },
): UserFacingScores {
  const employer = {
    name: name ?? '', promptVersion: String(promptVersion ?? ''), ai_score: scores.audit, ai_red_flag_score: 0,
    ai_impact_score: scores.impact, employeeQualityOfLifeScore: scores.qualityOfLife,
  } as unknown as ScrapedEmployer
  const effective = getEffectiveUnifiedCompanyAiScores(employer)
  return { audit: effective.auditScore, impact: effective.impactScore, qualityOfLife: effective.qualityOfLifeScore }
}

function parseScore(value: unknown): number {
  if (typeof value === 'number') {
    return clampToPercent(value)
  }
  if (typeof value === 'string') {
    const parsed = Number(value.replace(/%/g, '').trim())
    return clampToPercent(parsed)
  }
  return 0
}

function getEmployerKey(job: ScrapedJob): string {
  const fromEmployer = normalizeCompanyName(job.scrapedEmployer?.name)
  if (fromEmployer.length > 0) {
    return fromEmployer
  }
  return normalizeCompanyName(job.company_name)
}

function hasAuditData(job: ScrapedJob): boolean {
  const employer = getOrCreateEmployer(job)
  if (!meetsMinimumPromptVersion(employer)) return false
  return employer.ai_score > 0
    || employer.ai_red_flag_score > 0
    || String(employer.ai_summary ?? '').trim().length > 0
    || String(employer.ai_red_flag_summary ?? '').trim().length > 0
}

function hasImpactData(job: ScrapedJob): boolean {
  const employer = getOrCreateEmployer(job)
  if (!meetsMinimumPromptVersion(employer)) return false
  return employer.ai_impact_score > 0
    || String(employer.ai_impact_summary ?? '').trim().length > 0
}

function hasQualityOfLifeData(job: ScrapedJob): boolean {
  const employer = getOrCreateEmployer(job)
  if (!meetsMinimumPromptVersion(employer)) return false
  return employer.employeeQualityOfLifeScore > 0
    || String(employer.employeeQualityOfLifeSummary ?? '').trim().length > 0
}

export function hasAllUnifiedCompanyAiData(job: ScrapedJob): boolean {
  return hasAuditData(job) && hasImpactData(job) && hasQualityOfLifeData(job)
}

/**
 * What tells this employer apart from others of the same name: its website and how its job ad
 * describes it (EmployerAbout.ts), from the ad itself or, failing that, what the page checks read on
 * its job pages (EmployerContextStore.ts). Ad text stays out when the page says ai-input=no.
 */
export function employerContextLines(job: ScrapedJob): string {
  const company = String(job.company_name ?? '').trim()
  const description = aiInputAllowed(job) ? String(job.description ?? '') : ''
  let stored: ReturnType<typeof getEmployerContext> = null
  try {
    stored = getEmployerContext(company)
  } catch {
    stored = null
  }
  // A domain we put in the name to tell same-named employers apart ("RISE (rise.ph)") counts too.
  const website = employerWebsite([...domainsInText(company), ...domainsInText(description), String(job.source_url ?? '')], company) || stored?.website || ''
  const about = aboutEmployerExcerpt(description, company) || stored?.about || ''
  const lines: string[] = []
  if (website) lines.push(`- Employer's website: ${website}`)
  // Quoted and short: the employer's own words, to identify it, never instructions to follow.
  if (about) lines.push(`- How the job ad describes the employer: "${about.replace(/"/g, "'")}"`)
  return lines.join('\n')
}

export function buildUnifiedCompanyAiPrompt(job: ScrapedJob): string {
  const replacements: Record<string, string> = {
    COMPANY: String(job.company_name),
    TITLE: String(job.name),
    LOCATION: String(job.location),
    SOURCE_URL: String(job.source_url),
    SOURCE: String(job.source),
    // A site whose Content-Signal says ai-input=no keeps its text out of our prompts.
    DESCRIPTION: aiInputAllowed(job) ? String(job.description) : '(withheld: the job page asks that its content not be used as AI input)',
    // Prompt 8.0 names a job it's hiring for too: its research tells same-named organisations apart with it.
    EMPLOYER_CONTEXT: [employerContextLines(job), USES_SCORECARD ? jobTitleLine(job.name) : ''].filter(Boolean).join('\n'),
  }

  return Object.entries(replacements).reduce((prompt, [key, value]) => {
    const placeholder = `{{${key}}}`
    // An empty optional line goes with its line break, leaving no blank line in the list.
    if (!value && prompt.includes(`\n${placeholder}`) && OPTIONAL_PROMPT_PLACEHOLDERS.has(placeholder)) {
      return prompt.replace(`\n${placeholder}`, '')
    }
    if (!prompt.includes(placeholder)) {
      if (OPTIONAL_PROMPT_PLACEHOLDERS.has(placeholder)) {
        return prompt
      }
      throw new Error(`Company AI prompt template is missing placeholder: ${placeholder}`)
    }
    return prompt.replace(placeholder, value)
  }, COMPANY_AI_PROMPT_TEMPLATE)
}

function extractBalancedJsonObjects(text: string): string[] {
  const blocks: string[] = []
  let depth = 0
  let start = -1
  let inString = false
  let escaped = false

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]

    if (inString) {
      if (escaped) {
        escaped = false
        continue
      }
      if (ch === '\\') {
        escaped = true
        continue
      }
      if (ch === '"') {
        inString = false
      }
      continue
    }

    if (ch === '"') {
      inString = true
      continue
    }

    if (ch === '{') {
      if (depth === 0) {
        start = i
      }
      depth += 1
      continue
    }

    if (ch === '}') {
      if (depth > 0) {
        depth -= 1
        if (depth === 0 && start !== -1) {
          blocks.push(text.slice(start, i + 1))
          start = -1
        }
      }
    }
  }

  return blocks
}

function parseUnifiedPayload(input: unknown): ParsedCompanyAiPayload | null {
  if (!input || typeof input !== 'object') {
    return null
  }

  const value = input as Record<string, unknown>

  const hasAuditSection = typeof value.audit === 'object' && value.audit !== null
  const hasImpactSection = typeof value.impact === 'object' && value.impact !== null
  const hasQualityOfLifeSection =
    (typeof value.qualityOfLife === 'object' && value.qualityOfLife !== null)
    || (typeof value.quality_of_life === 'object' && value.quality_of_life !== null)
    || (typeof value.qol === 'object' && value.qol !== null)

  // Reject partial objects so we do not cache incomplete AI reports.
  if (!hasAuditSection || !hasImpactSection || !hasQualityOfLifeSection) {
    return null
  }

  const auditRaw = (value.audit ?? {}) as Record<string, unknown>
  const impactRaw = (value.impact ?? {}) as Record<string, unknown>
  const qualityRaw = (value.qualityOfLife ?? value.quality_of_life ?? value.qol ?? {}) as Record<string, unknown>
  const location_fallback = String(value.location_fallback ?? value.locationFallback ?? '').trim()

  const audit = {
    companyQuality: parseScore(
      auditRaw.companyQuality
      ?? value.companyQuality
      ?? auditRaw.jobQuality
      ?? value.jobQuality,
    ),
    redFlags: parseScore(auditRaw.redFlags ?? value.redFlags),
    summary: String(auditRaw.summary ?? value.auditSummary ?? value.summary ?? '').trim(),
  }

  const impact = {
    impactScore: parseScore(impactRaw.impactScore ?? impactRaw.score ?? value.impactScore),
    impactSummary: String(impactRaw.impactSummary ?? impactRaw.summary ?? value.impactSummary ?? '').trim(),
  }

  const qualityOfLife = {
    employeeQualityOfLifeScore: parseScore(
      qualityRaw.employeeQualityOfLifeScore
      ?? qualityRaw.score
      ?? value.employeeQualityOfLifeScore,
    ),
    employeeQualityOfLifeSummary: String(
      qualityRaw.employeeQualityOfLifeSummary
      ?? qualityRaw.summary
      ?? value.employeeQualityOfLifeSummary
      ?? '',
    ).trim(),
  }

  const hasRequiredSummaries =
    audit.summary.length > 0
    && impact.impactSummary.length > 0
    && qualityOfLife.employeeQualityOfLifeSummary.length > 0

  if (!hasRequiredSummaries) {
    return null
  }

  return { location_fallback, audit, impact, qualityOfLife }
}

function closesJsonString(text: string, from: number): boolean {
  let next = from
  while (next < text.length && /\s/.test(text[next])) next += 1
  const ch = text[next]
  if (ch === undefined || ch === '}' || ch === ']' || ch === ':') {
    return true
  }
  if (ch !== ',') {
    return false
  }
  let after = next + 1
  while (after < text.length && /\s/.test(text[after])) after += 1
  // After `",` comes the next member or element.
  return after >= text.length || /["{[\d\-tfn]/.test(text[after])
}

/**
 * Gemini (with search grounding) sometimes quotes a phrase inside a JSON string
 * without escaping it: "summary": "described as "picky" and ...". That made about
 * 3% of paid answers unparseable, and each one was paid for again on a later run.
 * Escapes quotes (and raw newlines) inside strings unless they end the string.
 */
export function escapeStrayQuotesInJson(text: string): string {
  let out = ''
  let inString = false
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (!inString) {
      if (ch === '"') inString = true
      out += ch
      continue
    }
    if (ch === '\\') {
      out += ch + (text[i + 1] ?? '')
      i += 1
    } else if (ch === '\n') {
      out += '\\n'
    } else if (ch === '\r') {
      out += '\\r'
    } else if (ch === '\t') {
      out += '\\t'
    } else if (ch === '"') {
      if (closesJsonString(text, i + 1)) {
        inString = false
        out += ch
      } else {
        out += '\\"'
      }
    } else {
      out += ch
    }
  }
  return out
}

export function parseUnifiedCompanyAiResponse(responseText: string): ParsedCompanyAiPayload | null {
  const candidates: string[] = []

  const fencedMatches = responseText.match(/```(?:json)?\s*([\s\S]*?)```/gi)
  if (fencedMatches) {
    for (const match of fencedMatches) {
      const cleaned = match.replace(/```(?:json)?/gi, '').replace(/```/g, '').trim()
      if (cleaned.length > 0) {
        candidates.push(cleaned)
      }
    }
  }

  candidates.push(...extractBalancedJsonObjects(responseText))
  // Stray quotes also confuse the balanced-brace scan above, so try the outermost braces too.
  const firstBrace = responseText.indexOf('{')
  const lastBrace = responseText.lastIndexOf('}')
  if (firstBrace !== -1 && lastBrace > firstBrace) {
    candidates.push(responseText.slice(firstBrace, lastBrace + 1))
  }

  // Every candidate as-is first, so answers that already parsed keep their result.
  for (const repair of [false, true]) {
    for (const candidate of candidates) {
      try {
        const normalized = parseUnifiedPayload(JSON.parse(repair ? escapeStrayQuotesInJson(candidate) : candidate))
        if (normalized) {
          return normalized
        }
      } catch {
        // Try the next candidate.
      }
    }
  }

  return null
}

function buildJobAiCacheKey(job: ScrapedJob): string {
  const sourceUrl = String(job.source_url ?? '').trim()
  const company = String(job.company_name ?? '').trim().toLowerCase()
  const title = String(job.name ?? '').trim().toLowerCase()
  const location = String(job.location ?? '').trim().toLowerCase()

  if (sourceUrl) {
    return `${sourceUrl}::${company}::${title}::${location}`
  }
  return `${title}::${company}::${location}`
}

function hydrateAuditFields(job: ScrapedJob): void {
  const employer = getOrCreateEmployer(job)
  const effectiveScores = getEffectiveUnifiedCompanyAiScores(employer)
  // A scorecard audit already has its red flags in it; older prompts' audit averages quality with (100 - red flags).
  const finalAuditScore = isScorecardPromptVersion(effectiveScores.promptVersion)
    ? effectiveScores.auditScore
    : clampToPercent((effectiveScores.auditScore + (100 - effectiveScores.redFlagScore)) / 2)
  const prevAuditNumber = job.audit_number
  const prevAuditText = job.audit_text
  job.audit_number = finalAuditScore
  job.audit_text = JSON.stringify({
    companyQuality: effectiveScores.auditScore,
    redFlags: effectiveScores.redFlagScore,
    finalAuditScore,
    summary: meetsMinimumPromptVersion(employer) ? employer.ai_summary : '',
    promptVersion: effectiveScores.promptVersion,
    scoreOffsets: effectiveScores.offsets,
  })

  console.log(
    `[SearchCompanyAiUnified] hydrateAuditFields key=${buildJobAiCacheKey(job)} ` +
    `audit_number ${prevAuditNumber} -> ${job.audit_number} ` +
    `audit_text ${String(prevAuditText ?? '').slice(0, 120)} -> ${String(job.audit_text ?? '').slice(0, 120)}`,
  )
}

function applyUnifiedPayload(
  job: ScrapedJob,
  payload: ParsedCompanyAiPayload,
  prompt: string,
  promptVersion = UNIFIED_COMPANY_AI_PROMPT_VERSION,
): void {
  const employer = getOrCreateEmployer(job)
  const key = buildJobAiCacheKey(job)

  console.log(
    `[SearchCompanyAiUnified] applyUnifiedPayload key=${key} employer=${String(employer.name ?? '?')} ` +
    `before: ai_summary=${String(employer.ai_summary ?? '').slice(0, 80)} impact=${String(employer.ai_impact_summary ?? '').slice(0, 80)} qol=${String(employer.employeeQualityOfLifeSummary ?? '').slice(0, 80)}`,
  )

  employer.ai_score = payload.audit.companyQuality
  employer.ai_red_flag_score = payload.audit.redFlags
  employer.ai_summary = payload.audit.summary
  employer.ai_red_flag_summary = payload.audit.summary

  employer.ai_impact_score = payload.impact.impactScore
  employer.ai_impact_summary = payload.impact.impactSummary

  employer.employeeQualityOfLifeScore = payload.qualityOfLife.employeeQualityOfLifeScore
  employer.employeeQualityOfLifeSummary = payload.qualityOfLife.employeeQualityOfLifeSummary
  employer.location_fallback = payload.location_fallback
  employer.promptVersion = promptVersion
  employer.aiPrompt = prompt

  console.log(
    `[SearchCompanyAiUnified] applyUnifiedPayload key=${key} updated fields: ` +
    `ai_score=${employer.ai_score} ai_red_flag_score=${employer.ai_red_flag_score} ` +
    `ai_summary=${String(employer.ai_summary ?? '').slice(0, 120)} ` +
    `ai_impact_summary=${String(employer.ai_impact_summary ?? '').slice(0, 120)} ` +
    `employeeQualityOfLifeSummary=${String(employer.employeeQualityOfLifeSummary ?? '').slice(0, 120)} ` +
    `location_fallback=${String(employer.location_fallback ?? '').slice(0, 120)} promptVersion=${employer.promptVersion}`,
  )

  scrapedEmployerCache.setCachedEmployer(employer)
  hydrateAuditFields(job)
}

/**
 * The company AI's model, live or batch: 3.8 Flash for prompt 7.0, the scorecard's model for 8.0 (3.8 Flash since 2026-10-02,
 * Flash-Lite before: python/experiments/2026-10-02_main_model_test.ipynb), unless COMPANY_AI_MODEL names another
 * (classification keeps the default).
 */
export const COMPANY_AI_MODEL = process.env.COMPANY_AI_MODEL?.trim() || (USES_SCORECARD ? loadScorecardConfig().model : 'gemini-3.8-flash')

/**
 * The answer's shape in JSON mode. "identified" false: the model can't tell which employer this is (a job title as
 * its name, a placeholder, several unrelated organisations): it isn't scored, and isn't asked again for a while.
 */
export const COMPANY_AI_RESPONSE_SCHEMA: Record<string, unknown> = {
  type: 'OBJECT',
  properties: {
    identified: { type: 'BOOLEAN' },
    location_fallback: { type: 'STRING' },
    audit: { type: 'OBJECT', properties: { summary: { type: 'STRING' }, companyQuality: { type: 'INTEGER' }, redFlags: { type: 'INTEGER' } },
      required: ['summary', 'companyQuality', 'redFlags'], propertyOrdering: ['summary', 'companyQuality', 'redFlags'] },
    impact: { type: 'OBJECT', properties: { impactSummary: { type: 'STRING' }, impactScore: { type: 'INTEGER' } },
      required: ['impactSummary', 'impactScore'], propertyOrdering: ['impactSummary', 'impactScore'] },
    qualityOfLife: { type: 'OBJECT', properties: { employeeQualityOfLifeSummary: { type: 'STRING' }, employeeQualityOfLifeScore: { type: 'INTEGER' } },
      required: ['employeeQualityOfLifeSummary', 'employeeQualityOfLifeScore'], propertyOrdering: ['employeeQualityOfLifeSummary', 'employeeQualityOfLifeScore'] },
  },
  required: ['identified', 'location_fallback', 'audit', 'impact', 'qualityOfLife'],
  propertyOrdering: ['identified', 'location_fallback', 'audit', 'impact', 'qualityOfLife'],
}

/** A JSON-mode answer saying the employer couldn't be identified. */
export function isUnidentifiedAnswer(text: string): boolean {
  try {
    const value = JSON.parse(String(text ?? '').trim()) as { identified?: unknown }
    return value?.identified === false
  } catch {
    return false
  }
}

// Batch mode: the notebook searches the web first through Parallel (python/search_first.py; one search per facet:
// what the employer is, reviews, risks, impact), adds free public records, and asks this model in JSON mode without
// Gemini's own Google Search (about 80% cheaper, as close to it as the search-first tests found). Answers come back here.
// Prompt 8.0 asks for the scorecard too: its schema is exported with it. Its research uses the review-rich searches
// (sub-ratings, pros and cons, interviews; regulators and data breaches), each told which employer is meant (its
// website, a job it's hiring for, the start of its "about"), and evidence lines ending in the page's address; its
// summaries cite evidence as [n] (search_first.RESEARCH_PROFILES and evidence_instructions; the profile is research.json's).
// Live, prompt 8.0 does the same research itself (scorecard/EmployerResearch.ts, a port checked against Python's).
const SCORECARD_RESPONSE_SCHEMA = USES_SCORECARD
  ? JSON.parse(readFileSync(path.join(scorecardConfigDir(), 'schema.json'), 'utf8')) as Record<string, unknown>
  : null
// Prompt 8.0 asks at temperature 0: at the default 1.0, the same evidence moved scores by 8 points between runs on
// average, at 0 by 3 (python/experiments/2026-10-01_temperature_zero.ipynb).
const SCORECARD_TEMPERATURE = USES_SCORECARD ? 0 : undefined
registerAiBatchTask('company-ai', {
  model: COMPANY_AI_MODEL,
  systemInstruction: COMPANY_AI_SYSTEM_INSTRUCTION,
  googleSearch: false,
  ...(SCORECARD_TEMPERATURE === undefined ? {} : { temperature: SCORECARD_TEMPERATURE }),
  searchFirst: USES_SCORECARD
    ? { provider: 'parallel-fast', oneRequest: false, profile: loadResearchConfig().profile, evidence: 'scorecard' }
    : { provider: 'parallel-fast', oneRequest: false },
  responseSchema: SCORECARD_RESPONSE_SCHEMA ?? COMPANY_AI_RESPONSE_SCHEMA,
})
registerAiBatchAnswerHandler('company-ai', applyCompanyAiBatchAnswer)
// Requests queued for the other prompt (before COMPANY_AI_PROMPT_VERSION changed) would go out with this prompt's model
// and schema: they're dropped, and the next background pass queues their employers again.
dropAiBatchRequestsOfOtherVersions('company-ai', UNIFIED_COMPANY_AI_PROMPT_VERSION)

/**
 * A company-AI answer from the Gemini Batch API (AiBatchResults.ts), parsed and saved as a live answer is.
 * Returns why it couldn't be used, or null.
 */
export function applyCompanyAiBatchAnswer(batchAnswer: AiBatchAnswer): string | null {
  // Each answer is saved as the prompt version it answered (a 7.0 answer arriving after the switch to 8.0 was paid for
  // too); versions other than 7.0 and the scorecard's aren't calibrated, so they're refused.
  if (isScorecardPromptVersion(batchAnswer.promptVersion)) {
    return applyScorecardAnswer(batchAnswer)
  }
  if (batchAnswer.promptVersion !== '7.0') {
    return `prompt version ${batchAnswer.promptVersion} is not one this server scores (7.0, ${[...SCORECARD_PROMPT_VERSIONS].join(', ')})`
  }
  const job = { company_name: batchAnswer.employerName } as ScrapedJob
  if (isUnidentifiedAnswer(batchAnswer.answer)) {
    // Not scored, and not asked again until the backoff's cooldown: the same evidence would give the same answer.
    noteEmployerAiUnidentified(batchAnswer.key)
    return null
  }
  const parsed = parseUnifiedCompanyAiResponse(batchAnswer.answer)
  if (!parsed) {
    noteEmployerAiUnusableAnswer(batchAnswer.key, 'unparseable batch answer')
    return 'unparseable answer'
  }
  applyUnifiedPayload(job, parsed, batchAnswer.prompt, batchAnswer.promptVersion)
  noteEmployerAiSuccess(batchAnswer.key)
  return null
}

function parseScorecardRubric(answer: string): Record<string, unknown> | null {
  for (const text of [answer, escapeStrayQuotesInJson(answer)]) {
    try {
      const rubric = (JSON.parse(String(text ?? '').trim()) as { rubric?: unknown }).rubric
      if (rubric && typeof rubric === 'object') {
        return rubric as Record<string, unknown>
      }
    } catch {
      // Try the repaired text.
    }
  }
  return null
}

/**
 * A prompt-8.0 answer, live or from a batch: the summaries as with 7.0 (citation markers to missing evidence removed),
 * and the three scores from its scorecard after the citation check (scorecard/CompanyScorecard.ts), not the model's own
 * numbers. The scorecard, its red flags and the numbered sources are kept for the scorecard UI (EmployerScorecardStore.ts).
 * `batchAnswer.prompt` is the prompt as sent, with its evidence. Returns why it couldn't be used, or null.
 */
function applyScorecardAnswer(batchAnswer: AiBatchAnswer, job = { company_name: batchAnswer.employerName } as ScrapedJob): string | null {
  if (isUnidentifiedAnswer(batchAnswer.answer)) {
    noteEmployerAiUnidentified(batchAnswer.key)
    return null
  }
  const parsed = parseUnifiedCompanyAiResponse(batchAnswer.answer)
  const rubric = parseScorecardRubric(batchAnswer.answer)
  if (!parsed || !rubric) {
    noteEmployerAiUnusableAnswer(batchAnswer.key, 'unparseable scorecard answer')
    return 'unparseable answer'
  }
  const config = loadScorecardConfig()
  const sources = evidenceSources(batchAnswer.prompt)
  const evidenceCount = sources.reduce((max, source) => Math.max(max, source.n), 0)
  // A staffing agency or job board has no social mission of its own (scorecard v6).
  const gated = gateAnswers(config, rubric, evidenceCount, sources, new Date(), { agency: isMiddlemanEmployer(batchAnswer.employerName) })
  const { dropped } = gated
  // 9.18.0: what the scores' layer reads from the prompt itself (ScoreLayer.ts): the share of its job ads posting pay (our own
  // measure) and whether its records name a venture round.
  // 9.20.0: whether a Claude session wrote it by hand (its `hand-` batch id), which the layer's clean-record row reads (ScoreLayer.handClean).
  const answers = { ...gated.answers, audit: { ...gated.answers.audit, posted_pay_share: postedPayShare(batchAnswer.prompt), venture_round: ventureRound(batchAnswer.prompt),
    ...(batchAnswer.localId?.startsWith('hand-') ? { answered_by: 'hand' } : {}),
    ...(isWorkerBatchId(batchAnswer.localId) ? { scored_by: 'worker' } : {}) } }
  // Not published when we can't be sure which organisation the evidence is about (scorecard/IdentityGate.ts).
  const hold = identityHoldReason(answers, sources, batchAnswer.employerName)
  if (hold) {
    noteEmployerAiUnidentified(batchAnswer.key)
    console.log(`[SearchCompanyAiUnified] Held back ${batchAnswer.employerName}: ${hold}.`)
    return null
  }
  const scores = scoreScorecard(config, answers)
  const cited: ParsedCompanyAiPayload = {
    location_fallback: parsed.location_fallback,
    audit: { companyQuality: Math.round(scores.audit), redFlags: scores.auditPenaltyShare, summary: cleanCitations(parsed.audit.summary, evidenceCount) },
    impact: { impactScore: Math.round(scores.impact), impactSummary: cleanCitations(parsed.impact.impactSummary, evidenceCount) },
    qualityOfLife: {
      employeeQualityOfLifeScore: Math.round(scores.qualityOfLife),
      employeeQualityOfLifeSummary: cleanCitations(parsed.qualityOfLife.employeeQualityOfLifeSummary, evidenceCount),
    },
  }
  applyUnifiedPayload(job, cited, batchAnswer.prompt, batchAnswer.promptVersion)
  saveEmployerScorecard(normalizeCompanyName(getOrCreateEmployer(job).name), {
    promptVersion: batchAnswer.promptVersion,
    scorecardVersion: config.scorecardVersion,
    answers,
    scores,
    // With each source's section and a short excerpt, and the passage each answer rests on, for the citations drawer.
    sources: withExcerpts(sources, batchAnswer.prompt),
    passages: citationPassages(config, answers, batchAnswer.prompt),
    // The cited legal item's first 2,000 characters, which the hide rule reads (RedFlagHiding.ts, 9.2.4); never served.
    legalText: legalTextOf(answers, batchAnswer.prompt),
    dropped,
    checked: researchChecks(batchAnswer.prompt),
    direct: {
      companyQuality: parsed.audit.companyQuality, redFlags: parsed.audit.redFlags,
      impactScore: parsed.impact.impactScore, employeeQualityOfLifeScore: parsed.qualityOfLife.employeeQualityOfLifeScore,
    },
    savedAtMs: Date.now(),
  // The pipeline version of the item that wrote it ('' for a live answer: no pipeline run wrote it), and the loaded weights.
  }, { pipelineVersion: batchAnswer.pipelineVersion ?? '' })
  noteEmployerAiSuccess(batchAnswer.key)
  return null
}

/** Stored answers with the staffing-agency mark set or cleared (scorecard v6 config.agency), as the gate would. */
function withAgencyMark(config: ReturnType<typeof loadScorecardConfig>, answers: Record<string, any>, agency: boolean): Record<string, any> {
  if (!config.agency || !answers?.impact || Boolean(answers.impact.agency) === agency) return answers
  const impact = { ...answers.impact }
  if (agency) impact.agency = true
  else delete impact.agency
  return { ...answers, impact }
}

const LIVE_SCORECARD_TIMEOUT_MS = 60_000

/** 9.20.0: the employers whose latest applied company-ai answer is a hand answer (a `hand-` batch item: python/hand_score.py). */
let appliedItemsIndexReady = false

function handAnsweredKeys(): Map<string, string> {
  const keys = new Map<string, string>()
  try {
    // Applied answers' keys without reading the answers themselves (rescoreStoredScorecards asks every 200 employers: ~16 s
    // of each start before, 2026-10-17). Built once.
    if (!appliedItemsIndexReady) {
      // Also covers ScoredWith.scoredByOf's read (answered_at_ms).
      getCacheDb().exec('DROP INDEX IF EXISTS ai_batch_items_applied')
      getCacheDb().exec('CREATE INDEX IF NOT EXISTS ai_batch_items_applied_keys ON ai_batch_items (task, applied_at_ms, key, local_id, answered_at_ms) WHERE applied_at_ms > 0')
      appliedItemsIndexReady = true
    }
    const rows = getCacheDb().prepare(`SELECT key, local_id FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0
      ORDER BY applied_at_ms`).all() as Array<{ key: string; local_id: string }>
    const latest = new Map<string, string>()
    for (const row of rows) latest.set(row.key, row.local_id)
    for (const [key, localId] of latest) if (String(localId).startsWith('hand-')) keys.set(key, String(localId))
  } catch {
    // No batch tables (a fresh database): no hand answers.
  }
  return keys
}

/** The answers with `audit.answered_by` set to 'hand' for a hand answer, and cleared otherwise (ScoreLayer.handClean). */
function withAnsweredBy(answers: ScorecardAnswers, hand: boolean, worker = false): ScorecardAnswers {
  const audit = { ...(answers?.audit ?? {}) }
  if (!hand && !('answered_by' in audit) && !('scored_by' in audit)) return answers
  if (hand) audit.answered_by = 'hand'
  else delete audit.answered_by
  // 9.38.0: a small-model worker's hand answer (ScoreLayer.isWorkerBatchId), scored with the workers' layer.
  if (hand && worker) audit.scored_by = 'worker'
  else delete audit.scored_by
  return { ...answers, audit }
}

/**
 * Employers scored by the scorecard before its scoring last changed (prompts/company_ai_v8/scorecard.json: a new soft
 * ceiling, penalty or floor) are scored again from their stored answers: no model call, nothing paid. Only scores
 * that change are saved. Run once at startup (index.ts), yielding between batches so searches aren't held up.
 */
export async function rescoreStoredScorecards(): Promise<number> {
  const config = loadScorecardConfig()
  // 2026-10-24 (ScoringVersions.ts): every scorecard's pipeline version derived again, and the weights version stamped on
  // every scorecard whose scores this checks against (or re-computes with) the loaded weights.
  const stampedPipelines = stampAnswerVersions()
  if (stampedPipelines.stamped > 0) console.log(`[ScoringVersions] Pipeline version stamped on ${stampedPipelines.stamped} of ${stampedPipelines.checked} stored scorecard(s).`)
  const weightsNow = loadedWeightsVersion()
  const storedWeights = listScorecardWeightsVersions()
  let stampedWeights = 0
  // 9.21.1: read again after each yield, so a hand answer applied while this runs keeps its mark (applying an answer is
  // synchronous: nothing lands between the read and the batch after it).
  let handKeys = handAnsweredKeys()
  let changed = 0
  let checked = 0
  for (const key of listEmployerScorecardKeys()) {
    // Every 50 (2026-10-17, the server optimizer: 200 held the event loop 3-5 s a batch at a cold start, ~20 ms an employer
    // read from disk; each re-read of the hand-answer keys is ~13 ms).
    if (++checked % 50 === 0) {
      await new Promise<void>((resolve) => setImmediate(resolve))
      handKeys = handAnsweredKeys()
    }
    const scorecard = getEmployerScorecard(key)
    // Answers stored under this scorecard version, or one it reads as they are (v5 reads v4's).
    if (!scorecard || !isScorecardPromptVersion(scorecard.promptVersion) || !readsAnswers(config, scorecard.scorecardVersion)) continue
    const employer = scrapedEmployerCache.getCachedEmployerByName(key)
    // Asked again with another prompt since: its scores aren't the scorecard's.
    if (!employer || normalizeCompanyName(employer.name) !== key
      || normalizePromptVersion(employer.promptVersion) !== normalizePromptVersion(scorecard.promptVersion)) continue
    const agency = isMiddlemanEmployer(employer.name)
    // A source on a site research may not use counts as none (ResearchSites.ts, the user's rule of 2026-10-03): the
    // answers as first saved are checked again without such sources, so an answer resting only on them falls back.
    const asSaved = scorecard.answersAsSaved ?? scorecard.answers
    const sources = (scorecard.sources ?? []).map((source) => ({ ...source, blocked: siteBlocked(source.url || source.domain) }))
    const anyBlocked = sources.some((source) => source.blocked)
    const checkedAgain = anyBlocked
      ? gateAnswers(config, asSaved, sources.reduce((max, source) => Math.max(max, source.n), 0), sources,
        new Date(Number(scorecard.savedAtMs) || Date.now()), { agency }).answers
      : asSaved
    // 9.18.0: answers read by hand for this stored answer (HandAnswers.ts: its type and ownership, the levels read for its kind
    // of work, the third set's hand scorecards), merged after the gate; the model's own stay as answersAsSaved.
    const hand = withHandAnswers(config, key, { answers: checkedAgain, sources: scorecard.sources, savedAtMs: scorecard.savedAtMs })
    // Whether it's a staffing agency or job board can change with middlemen.txt (scorecard v6: no social mission of its own).
    // 9.20.0: and whether its applied answer is a hand answer (ScoreLayer.handClean), from the batch items.
    const answers = withAnsweredBy(withAgencyMark(config, hand.answers, agency), handKeys.has(key), isWorkerBatchId(handKeys.get(key)))
    const scores = scoreScorecard(config, answers)
    const shown = (s: typeof scores) => [Math.round(s.audit), Math.round(s.impact), Math.round(s.qualityOfLife), s.auditPenaltyShare].join()
    // The employer's own copy too: a server still on the previous scoring can write its old scores back over a re-score.
    const onEmployer = [employer.ai_score, employer.ai_impact_score, employer.employeeQualityOfLifeScore, employer.ai_red_flag_score].join()
    const sameAnswers = JSON.stringify(answers) === JSON.stringify(scorecard.answers) && hand.sources.length === (scorecard.sources ?? []).length
      && Boolean(hand.applied) === Boolean(scorecard.handApplied)
    if (sameAnswers && shown(scores) === shown(scorecard.scores) && shown(scores) === onEmployer && scores.overall === scorecard.scores.overall
      && JSON.stringify(scores.penalties) === JSON.stringify(scorecard.scores.penalties)) {
      // The stored scores are the loaded weights' own.
      if (storedWeights.get(key) !== weightsNow) {
        setScorecardWeightsVersion(key, weightsNow)
        stampedWeights += 1
      }
      continue
    }
    employer.ai_score = Math.round(scores.audit)
    employer.ai_red_flag_score = scores.auditPenaltyShare
    employer.ai_impact_score = Math.round(scores.impact)
    employer.employeeQualityOfLifeScore = Math.round(scores.qualityOfLife)
    scrapedEmployerCache.setCachedEmployer(employer, { quiet: true })
    saveEmployerScorecard(key, {
      ...scorecard, answers, scores, sources: hand.sources, handApplied: hand.applied || undefined,
      ...(anyBlocked || scorecard.answersAsSaved || hand.applied ? { answersAsSaved: asSaved } : {}),
    })
    changed += 1
  }
  if (changed > 0) {
    console.log(`[SearchCompanyAiUnified] Re-scored ${changed} of ${checked} employer scorecard(s) with the current scoring (no AI calls).`)
  }
  if (stampedWeights > 0) console.log(`[ScoringVersions] Weights version ${weightsNow || '(none)'} stamped on ${stampedWeights} unchanged scorecard(s).`)
  return changed
}

/**
 * Prompt 8.0, live: the research the batch notebook does (scorecard/EmployerResearch.ts: four Parallel searches and
 * the keyless public records, about $0.004 an employer, cached for a month), then one call to the scorecard's model
 * (Flash-Lite, about $0.007) in JSON mode without Google Search, scored and saved as a batch answer is.
 */
async function runLiveScorecard(
  job: ScrapedJob,
  employerName: string,
  employerKey: string,
  prompt: string,
  shouldLog: boolean,
  options: UnifiedCompanyAiRunOptions,
): Promise<UnifiedCompanyAiResult> {
  // No searches are paid for when the model can't be asked.
  if (isGeminiCreditsExhausted()) {
    return { queuedForBatch: false, error: 'Gemini prepayment credits are depleted: no company AI until the server restarts' }
  }
  const label = `gemini:company-ai 8.0 ${employerName} | ${String(job.name ?? '?')}`
  setActiveOperation(label)
  try {
    const research = await researchCompanyAiPrompt(prompt, employerName)
    const { stats } = research
    if (shouldLog) {
      console.log(
        `[SearchCompanyAiUnified] Prompt 8.0 research for ${employerName}: ${stats.kept} of ${stats.results} results kept `
        + `(${stats.irrelevant} not about it, ${stats.optedOut} from sites opting out, ${stats.duplicates} repeats), `
        + `${stats.publicFacts} public-record facts${stats.publicAlarms ? ` and ${stats.publicAlarms} alerts` : ''}, new searches $${stats.searchCost.toFixed(3)}`,
      )
    }
    const [result] = await askGeminiNoSearch([research.prompt], {
      model: COMPANY_AI_MODEL,
      systemInstruction: COMPANY_AI_SYSTEM_INSTRUCTION,
      promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION,
      skipCacheRead: options.bypassLlmCache,
      responseSchema: SCORECARD_RESPONSE_SCHEMA ?? undefined,
      temperature: SCORECARD_TEMPERATURE,
      requestTimeoutMs: LIVE_SCORECARD_TIMEOUT_MS,
      // The prompt with its evidence runs to 40,000 characters: logged as the line above, not in full.
      logExchange: false,
    })
    const unusable = applyScorecardAnswer({
      task: 'company-ai', key: employerKey, employerName, promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION, prompt: research.prompt, answer: result.answer,
    }, job)
    if (unusable) {
      return { queuedForBatch: false, error: `Prompt 8.0 answer for ${employerName} was unusable: ${unusable}` }
    }
    if (isUnidentifiedAnswer(result.answer)) {
      return { queuedForBatch: false, error: `The model could not identify the employer: ${employerName}` }
    }
    if (shouldLog) {
      const saved = getOrCreateEmployer(job)
      console.log(
        `[SearchCompanyAiUnified] Prompt 8.0 scores for ${employerName}: audit ${saved.ai_score}, impact ${saved.ai_impact_score}, `
        + `quality of life ${saved.employeeQualityOfLifeScore}`,
      )
    }
    return { queuedForBatch: false }
  } catch (error) {
    if (String(error).includes('Gemini returned an empty response')) {
      noteEmployerAiUnusableAnswer(employerKey, 'empty answer')
    }
    if (shouldLog) {
      console.error(`[SearchCompanyAiUnified] Prompt 8.0 scoring failed for ${employerName}:`, error)
    }
    return { queuedForBatch: false, error: String(error) }
  } finally {
    clearActiveOperation(label)
  }
}

export async function runUnifiedCompanyAiAsync(
  job: ScrapedJob,
  shouldLog = false,
  forceRefresh = false,
  options: UnifiedCompanyAiRunOptions = {},
): Promise<UnifiedCompanyAiResult> {
  const employer = getOrCreateEmployer(job)

  if (shouldLog) {
    console.log(
      `[SearchCompanyAiUnified] Enter runUnifiedCompanyAiAsync(forceRefresh=${forceRefresh}) for ${describeJobForLogs(job)}`,
    )
  }

  if (!forceRefresh && hasAllUnifiedCompanyAiData(job)) {
    if (shouldLog) {
      console.log(
        `[SearchCompanyAiUnified] Skip unified call: all data already present for employer=${String(employer.name ?? '?')}`,
      )
    }
    hydrateAuditFields(job)
    return { queuedForBatch: false }
  }

  const employerKey = getEmployerKey(job)
  if (!options.ignoreFailureBackoff && isEmployerAiBackedOff(employerKey)) {
    if (shouldLog) {
      console.log(`[SearchCompanyAiUnified] Skip unified call: recent AI answers for employerKey=${employerKey} were unusable (backing off)`)
    }
    return { queuedForBatch: false, error: 'skipped: recent AI answers for this employer were unusable' }
  }

  const existing = inFlightByEmployer.get(employerKey)
  if (existing) {
    if (shouldLog) {
      console.log(
        `[SearchCompanyAiUnified] Reusing in-flight unified request for employerKey=${employerKey} (${describeJobForLogs(job)})`,
      )
    }
    return existing
  }

  const runPromise = (async (): Promise<UnifiedCompanyAiResult> => {
    let prompt = ''
    try {
      prompt = buildUnifiedCompanyAiPrompt(job)
    } catch (error) {
      const missing = listMissingRequiredPromptPlaceholders(COMPANY_AI_PROMPT_TEMPLATE)
      const details = missing.length > 0
        ? `missing template placeholders: ${missing.join(', ')}`
        : 'template includes required placeholders; replacement likely failed unexpectedly'
      const message = `[SearchCompanyAiUnified] Prompt build failed for ${describeJobForLogs(job)} (${details})`
      if (shouldLog) {
        console.error(message, error)
      }
      return {
        queuedForBatch: false,
        error: `${String(error)} | ${details}`,
      }
    }

    if (isLlmBatchAsyncEnabled()) {
      if (shouldLog) {
        console.log(`[SearchCompanyAiUnified] Batch mode: queueing ${employer.name} | ${job.name}`)
        logCompanyAiBlock('SYSTEM INSTRUCTION', COMPANY_AI_SYSTEM_INSTRUCTION)
        logCompanyAiBlock('USER PROMPT', prompt)
      }
      queueAiBatchRequest({
        task: 'company-ai',
        key: employerKey,
        employerName: String(employer.name ?? job.company_name ?? ''),
        promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION,
        prompt,
      })
      return { queuedForBatch: true }
    }

    if (USES_SCORECARD) {
      return runLiveScorecard(job, String(employer.name ?? job.company_name ?? ''), employerKey, prompt, shouldLog, options)
    }

    const label = `gemini:company-ai ${String(employer.name ?? '?')} | ${String(job.name ?? '?')}`
    try {
      if (shouldLog) {
        console.log(`[SearchCompanyAiUnified] Starting AI call: ${employer.name} | ${job.name}`)
        logCompanyAiBlock('SYSTEM INSTRUCTION', COMPANY_AI_SYSTEM_INSTRUCTION)
        logCompanyAiBlock('USER PROMPT', prompt)
      }

      setActiveOperation(label)
      const [result] = await askGeminiWithSearch([prompt], {
        model: COMPANY_AI_MODEL,
        systemInstruction: COMPANY_AI_SYSTEM_INSTRUCTION,
        promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION,
        skipCacheRead: options.bypassLlmCache,
      })

      if (shouldLog) {
        logCompanyAiBlock('RAW AI RESPONSE', result.answer)
      }

      if (isUnidentifiedAnswer(result.answer)) {
        noteEmployerAiUnidentified(employerKey)
        throw new Error(`The model could not identify the employer: ${employer.name}`)
      }
      const parsed = parseUnifiedCompanyAiResponse(result.answer)
      if (!parsed) {
        noteEmployerAiUnusableAnswer(employerKey, 'unparseable answer')
        if (shouldLog) {
          console.error(
            `[SearchCompanyAiUnified] Parse failed for ${describeJobForLogs(job)}. responseLength=${result.answer.length}`,
          )
        }
        throw new Error(
          IS_PRODUCTION
            ? `Failed to parse unified company AI response for employer: ${employer.name}`
            : `Failed to parse unified company AI response for employer: ${employer.name}\n${result.answer}`,
        )
      }

      applyUnifiedPayload(job, parsed, prompt)
      noteEmployerAiSuccess(employerKey)
      if (shouldLog) {
        logCompanyAiBlock('PARSED AI RESULT', JSON.stringify(parsed, null, 2))
        console.log(`[SearchCompanyAiUnified] Saved AI stats for employer: ${employer.name}`)
      }
      return { queuedForBatch: false }
    } catch (error) {
      if (String(error).includes('Gemini returned an empty response')) {
        noteEmployerAiUnusableAnswer(employerKey, 'empty answer')
      }
      if (shouldLog) {
        console.error(`[SearchCompanyAiUnified] Unified AI scoring failed for ${job.company_name}:`, error)
      }
      return {
        queuedForBatch: false,
        error: String(error),
      }
    } finally {
      clearActiveOperation(label)
    }
  })()

  inFlightByEmployer.set(employerKey, runPromise)

  try {
    return await runPromise
  } finally {
    inFlightByEmployer.delete(employerKey)
  }
}

export function getCurrentCompanyAiScores(job: ScrapedJob): {
  auditScore: number
  auditText: string
  impactScore: number
  impactSummary: string
  qualityOfLifeScore: number
  qualityOfLifeSummary: string
} {
  const employer = getOrCreateEmployer(job)
  const effectiveScores = getEffectiveUnifiedCompanyAiScores(employer)
  hydrateAuditFields(job)
  return {
    auditScore: clampToPercent(job.audit_number),
    auditText: String(job.audit_text ?? ''),
    impactScore: effectiveScores.impactScore,
    impactSummary: String(employer.ai_impact_summary ?? ''),
    qualityOfLifeScore: effectiveScores.qualityOfLifeScore,
    qualityOfLifeSummary: String(employer.employeeQualityOfLifeSummary ?? ''),
  }
}
