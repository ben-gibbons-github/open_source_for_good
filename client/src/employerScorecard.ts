import { socket } from './socket'

export type ScorecardScoreName = 'audit' | 'qualityOfLife' | 'impact'

/** An evidence item an answer cites (server CompanyScorecard.CitedSource). */
export interface CitedSource {
  n: number; title: string; domain: string; url: string; via?: string
  /** For the citations drawer (2026-10-05): a short excerpt of the search result, the date the page states, its evidence
   * section, what the research searched for, and the day it ran. Older scorecards have none of these. */
  excerpt?: string; published?: string; section?: string; search?: string[]; retrieved?: string
  /** The passage the answer rests on: the claim checker's quote ('checked') or the passage matched to it ('matched'). */
  passage?: string; passageKind?: 'checked' | 'matched'
}

/** One question's part in a score (server searching/scorecard/CompanyScorecard.explainScorecard). */
export interface ScoreAnswerStep {
  key: string
  label: string
  ask: string
  answer: string
  known: boolean
  /** Its share of the score: what its answer earns above its question's lowest answer (which earns 0). */
  points: number
  sources?: CitedSource[]
  /** Nothing found, or not settled: what the research checked. */
  checked?: string
  /** Scorecard v11: the fact in its cited item that meets the medal's threshold ("CMS 5-star rating"). */
  fact?: string
}

/** A score as a sum (server CompanyScorecard.ScoreExplanation): base + each answer's share + added = final, none negative. */
export interface ScoreExplanation {
  /** The starting score: this employer's score with the lowest answer to every question. */
  base: number
  answers: ScoreAnswerStep[]
  /** What a rule adds after the answers (a floor that lifts the score). */
  added: Array<{ label: string; points: number }>
  /** The rules that shaped this employer's score, in words (weighed for size, soft ceiling, limited information, findings). */
  notes: string[]
  final: number
  /** Every source the score's answers cite. */
  sources?: CitedSource[]
}

export interface EmployerScorecardBreakdown {
  explanation: Record<ScorecardScoreName, ScoreExplanation> | null
  limited?: { audit: boolean; qualityOfLife: boolean }
  error?: string
}

/** One possible answer to a question (server CompanyScorecard.scorecardMatrix). */
export interface ScorecardMatrixOption {
  value: string
  name: string
  detail: string
  /**
   * What it earns, 0 or more: the employer's own answer, its share of the score; another, its share of the score it
   * would give. A list item: what it earns when found, or when absent (earnsWhen).
   */
  points: number
  earnsWhen?: 'found' | 'absent'
  /** Its medal: 0 Baseline, 1 Bronze, 2 Silver, 3 Gold, 4 Platinum, 5 Titanium, 6 Diamond (9.90.0). */
  medal?: number
  /** What the level takes: its explicit threshold, as the model is asked it. */
  threshold?: string
  /** A positive Area of Impact: a badge, not a medal (the server's BADGE_QUESTIONS). */
  badge?: boolean
  /** The employer's score with this answer instead (a list item: found or not, the other way from now). */
  score?: number
  chosen: boolean
  /** The question's ordinary answer (what most employers answer). */
  reference?: boolean
  /** The employer's answer: the sources it cites. */
  sources?: CitedSource[]
  /** The employer's answer when it found nothing or didn't settle the question: what the research checked. */
  checked?: string
  /** Scorecard v11: the employer's own medal's counted fact, from its cited item. */
  fact?: string
}

export interface ScorecardMatrixRow {
  key: string
  label: string
  ask: string
  kind: 'choice' | 'number' | 'list'
  options: ScorecardMatrixOption[]
  points: number
  note?: string
  /** false: a question not asked of this kind of employer (9.18.0: a staffing firm's placements for a hospital, say); its levels show what each earns. */
  relevant?: boolean
}

export interface ScorecardMatrixRule {
  /** cap, harmful: scorecard v11's medal rules (Reach and Impact Measurement capped by their categories; a harmful business). */
  kind: 'size' | 'lift' | 'ceiling' | 'limited' | 'flag' | 'flagLimit' | 'floor' | 'cap' | 'harmful'
  label: string
  detail: string
  applied: boolean
  /** An applied finding or floor: the sources of the answers behind it. */
  sources?: CitedSource[]
}

export interface ScorecardMatrix extends ScoreExplanation {
  rows: ScorecardMatrixRow[]
  rules: ScorecardMatrixRule[]
  /** Medals earned across the questions and ratings, of the most they could earn; questions not covered earn none. */
  medals?: { earned: number; max: number; uncovered: number }
}

/** What scored an employer (the server's ScoredWith.ts), for the medals view's debug block. */
export interface ScoredWith {
  /** N2: the figure beside each numeric medal (Reach, Philanthropy, Climate Solutions, Nature & Protected); null when unfilled. */
  medalNumbers?: Partial<Record<'reach' | 'philanthropy' | 'climate_solutions' | 'nature_protected', number | null>>
  answerPipeline?: string
  answeredBy?: string
  answeredAt?: string
  appliedAt?: string
  promptVersion: string
  scorecardVersion: string
  scoringPipeline?: string
  weights?: Record<ScorecardScoreName, number>
  sliderFactors?: Record<ScorecardScoreName, number>
  layer?: Record<ScorecardScoreName, { intercept: number; scale: number }>
  impactCarries?: number
  overall?: number
  handAnswers: boolean
  /** The versions stored with the scorecard (the pipeline its answer is on, the post-scoring weights that scored it) and the current ones. */
  storedPipelineVersion?: string
  storedWeightsVersion?: string
  currentPipelineVersion?: string
  currentWeightsVersion?: string
  /** The legal double check (the server's LegalChecks.ts): the date compared with, the check's date, the counter and the worst severity. */
  evidenceScoredAt?: string
  legalCheckAt?: string
  negativesAttributed?: number
  worstNegativeSeverity?: string
  legalCheckCurrent?: boolean
}

/**
 * The category an employer is evaluated as (the server's ScorecardCategory, 9.101.0): its organisation type's name, plural and
 * broad group, and how many questions its medals tray lists, the same for every employer of the type.
 */
export interface ScorecardCategory {
  type: string
  name: string
  plural: string
  group: string
  questions: number
  byScore: Record<ScorecardScoreName, number>
}

/** An employer's rubric grade (server ioOnEmployerScorecard: a rubric-graded employer's reply). Numbers are out of 100. */
export interface RubricPayload {
  impact: number
  qualityOfLife: number
  orgHealth: number
  overall: number
  /** Set by the grader; the public view shows nothing extra for it. */
  hide: boolean
  /** The rubric's version, like '1.0.0'. */
  version: string
  /** When it was graded, in epoch seconds. */
  gradedAt: number
}

export interface EmployerScorecardMatrix extends EmployerScorecardBreakdown {
  matrix?: Record<ScorecardScoreName, ScorecardMatrix>
  /** Present for a rubric-graded employer (no matrix, no explanation). */
  rubric?: RubricPayload
  employerName?: string
  category?: ScorecardCategory
  evaluatedAt?: string
  scoredWith?: ScoredWith
}

const TIMEOUT_MS = 10_000

const matrixCache = new Map<string, Promise<EmployerScorecardMatrix>>()

/** An employer's whole scorecard (every question's possible answers and the rules), for the scorecard tray. */
export function fetchEmployerScorecardMatrix(companyName: string): Promise<EmployerScorecardMatrix> {
  const key = companyName.trim().toLowerCase()
  const known = matrixCache.get(key)
  if (known) return known
  const request = new Promise<EmployerScorecardMatrix>((resolve) => {
    const timer = window.setTimeout(() => resolve({ explanation: null, error: 'The server did not answer' }), TIMEOUT_MS)
    socket.emit('employer:scorecard', { companyName, matrix: true }, (response: EmployerScorecardMatrix) => {
      window.clearTimeout(timer)
      resolve(response ?? { explanation: null })
    })
  })
  request.then((response) => { if (response.error) matrixCache.delete(key) })
  matrixCache.set(key, request)
  return request
}
