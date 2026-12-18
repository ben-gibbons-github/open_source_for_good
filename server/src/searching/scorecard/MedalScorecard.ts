import type { ScoreName, ScorecardAnswers } from './CompanyScorecard.js'

/**
 * Scorecard v11's medals (python/scorecard_v11.py, the owner's redesign of 2026-10-07): Impact scored for measured outcomes,
 * not fitted. Impact = base + the points of its medals - the points its harms take, kept within range; Org Health and
 * Quality of Life add their new categories' points (Executive Compensation, Worker Ownership) to their fitted scores. The
 * exported scorecard's `medals` block holds every number here; this module is its arithmetic, matched by scorecard_v11.py
 * (impact_score, explain_impact) in MedalScorecard.test.ts.
 */
/** step (9.90.0): a figure-set medal's half-step, 1 or 2 (python/medal_steps.py); shown as "Silver 2". */
export interface MedalLevel { name: string; points: number; medal: number; step?: number }
export interface MedalQuestion { key: string; owner: ScoreName; levels: MedalLevel[] }
export interface MedalsConfig {
  version: string
  base: number
  range: [number, number]
  noneFound: string
  questions: MedalQuestion[]
  /** A question whose medal never stands above the best medal among these (Reach, Impact Measurement). */
  capped: Record<string, string[]>
  /** A harmful business: its answer's points, and the answers that void the Impact medals (they hide the employer too). */
  harmful: { key: string; points: Record<string, number>; voids: string[] }
  /** Levels the tray doesn't offer: an employer with one is hidden on the live site. */
  hiddenLevels?: Record<string, string[]>
}

export function medalQuestion(medals: MedalsConfig, key: string): MedalQuestion | undefined {
  return medals.questions.find((question) => question.key === key)
}

/** A question that can take points away (Safety & Harm Reduction, the environment): it has a level below nothing found. */
export function isSigned(question: MedalQuestion): boolean {
  return question.levels.some((level) => level.points < 0)
}

/** The harmful-business answer that voids the Impact medals, if the employer has one. */
export function harmfulLevel(medals: MedalsConfig, answers: ScorecardAnswers): string | undefined {
  const value = answers?.impact?.[medals.harmful.key]
  return typeof value === 'string' && medals.harmful.voids.includes(value) ? value : undefined
}

function nothingFound(medals: MedalsConfig, question: MedalQuestion): MedalLevel {
  return question.levels.find((level) => level.name === medals.noneFound) ?? question.levels[question.levels.length - 1]
}

const NUMBER_WORDS: Record<string, number> = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  eleven: 11, twelve: 12, fifteen: 15, twenty: 20, thirty: 30, forty: 40, fifty: 50, hundred: 100, 'a hundred': 100, half: 0.5 }
const SCALES: Record<string, number> = { billion: 1e9, bn: 1e9, million: 1e6, mn: 1e6, m: 1e6, mio: 1e6, thousand: 1e3, k: 1e3 }

/** The largest count of people a fact states ("over 2.3 million children", "two million babies", "150,000 patients"), else null. */
export function statedCount(text: unknown): number | null {
  if (typeof text !== 'string' || !text) return null
  let best: number | null = null
  const take = (value: number) => { if (Number.isFinite(value) && (best === null || value > best)) best = value }
  // 2026-10-14: digit groups split by a comma, a space (also no-break and thin spaces), an apostrophe or (European) a dot are
  // one number: "203 379 residents" is 203,379, not 379; "203.379 Einwohner" is 203,379. A lone dot group before a scale word
  // stays a decimal ("1.500 million" is 1.5 million). Groups: 1 grouped digits, 2 their separator, 3 a decimal tail, 4 a plain
  // number, 5 scale (scorecard_v11.py _COUNT).
  for (const match of text.matchAll(/(?<![\d.,])(?:(\d{1,3}(?:([,. \u00a0\u202f\u2009'\u2019])\d{3})(?:\2\d{3})*)([.,]\d+)?|(\d+(?:[.,]\d+)?))(?!\d)\s*(billion|bn|million|mn|mio|m|thousand|k)?\b/gi)) {
    const [, grouped, sep, tail, plain, scale] = match
    const number = !grouped ? Number(plain.replace(',', '.'))
      : sep === '.' && scale && !tail && grouped.split('.').length === 2 ? Number(grouped)
        : Number(grouped.split(sep).join('')) + (tail ? Number('0.' + tail.slice(1)) : 0)
    take(number * (scale ? SCALES[scale.toLowerCase()] : 1))
  }
  for (const match of text.matchAll(/\b(a hundred|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|half)\s+(?:a\s+)?(billion|million|thousand)\b/gi)) {
    take(NUMBER_WORDS[match[1].toLowerCase()] * SCALES[match[2].toLowerCase()])
  }
  return best
}

/**
 * Each medal question's level as it counts: the answer's level (nothing found when it has none of the question's levels);
 * a capped question no higher than the best medal among its `capped` questions (Impact Measurement; Reach is uncapped
 * since 9.73.0, the owner, 2026-10-17: "Remove the cap & base the reach medals awarded based on the evidence only"); with a harmful business, no Impact medal
 * counts, nor Safety's or the environment's upper levels (their harms still do).
 */
export function countedLevels(medals: MedalsConfig, answers: ScorecardAnswers): Map<string, MedalLevel> {
  const out = new Map<string, MedalLevel>()
  for (const question of medals.questions) {
    const value = answers?.[question.owner]?.[question.key]
    out.set(question.key, question.levels.find((level) => level.name === value) ?? nothingFound(medals, question))
  }
  for (const [key, under] of Object.entries(medals.capped)) {
    const question = medalQuestion(medals, key)
    const level = out.get(key)
    if (!question || !level) continue
    const best = Math.max(0, ...under.map((other) => out.get(other)?.medal ?? 0))
    if (level.medal > best) out.set(key, question.levels.find((candidate) => candidate.medal === best) ?? nothingFound(medals, question))
  }
  if (harmfulLevel(medals, answers)) {
    for (const question of medals.questions) {
      const level = out.get(question.key)!
      if (question.owner === 'impact' && level.points > 0) out.set(question.key, nothingFound(medals, question))
    }
  }
  return out
}

/** Impact under v11: base + its medals' points (as they count) + a harmful business's points, within range. */
export function medalImpact(medals: MedalsConfig, answers: ScorecardAnswers): number {
  const counted = countedLevels(medals, answers)
  let value = medals.base
  for (const question of medals.questions) if (question.owner === 'impact') value += counted.get(question.key)!.points
  const harmful = answers?.impact?.[medals.harmful.key]
  if (typeof harmful === 'string') value += medals.harmful.points[harmful] ?? 0
  return Math.min(medals.range[1], Math.max(medals.range[0], value))
}

/** The points a score's new categories add (Org Health: Executive Compensation; Quality of Life: Worker Ownership). */
export function sidePoints(medals: MedalsConfig, answers: ScorecardAnswers, owner: ScoreName): number {
  const counted = countedLevels(medals, answers)
  return medals.questions.filter((question) => question.owner === owner).reduce((sum, question) => sum + counted.get(question.key)!.points, 0)
}

/**
 * Impact as the tray shows it, the start and every share 0 or more: the start is base with the lowest level of each
 * question (Safety's and the environment's are below nothing found); each answer adds its points over its question's
 * lowest. What a harmful business takes, or what lies above the range's top, comes out of the shares; with too little to
 * scale, the start comes down to the score. Matches python/scorecard_v11.explain_impact.
 */
export function medalShares(medals: MedalsConfig, answers: ScorecardAnswers):
  { start: number; shares: Array<{ key: string; level: MedalLevel; points: number }>; floor: number; final: number } {
  const counted = countedLevels(medals, answers)
  let start = medals.base
  const shares: Array<{ key: string; level: MedalLevel; points: number }> = []
  for (const question of medals.questions) {
    if (question.owner !== 'impact') continue
    const lowest = Math.min(...question.levels.map((level) => level.points))
    start += lowest
    const level = counted.get(question.key)!
    shares.push({ key: question.key, level, points: level.points - lowest })
  }
  const harmful = answers?.impact?.[medals.harmful.key]
  const taken = typeof harmful === 'string' ? medals.harmful.points[harmful] ?? 0 : 0
  const [low, high] = medals.range
  const sum = shares.reduce((total, share) => total + share.points, 0)
  const final = Math.min(high, Math.max(low, start + taken + sum))
  // The breakdown counts up from the start, every number 0 or more: what a harmful business takes, or what lies above the
  // range's top, comes out of the shares (scaled down); with too little to scale, the start comes down to the score.
  if (start + sum > final) {
    if (sum > 0 && final >= start) {
      for (const share of shares) share.points *= (final - start) / sum
    } else {
      start = final
      for (const share of shares) share.points = 0
    }
  }
  const floor = Math.max(0, final - start - shares.reduce((total, share) => total + share.points, 0))
  return { start, shares, floor, final }
}
