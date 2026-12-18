/**
 * Numbers first (9.92.0; the owner, 2026-10-20: "the numbers don't quite line up with the cited facts. We should have those
 * numbers hard coded into the medals matrix & then the medal is derived from the number"). Every level that rests on a number
 * shows that number beside its band in the tray, so the level and its figure can never disagree: "3.6 out of 5 on
 * glassdoor.com, 12,192 reviews (positive: 3.6 to 4.1 out of 5)", "the median posted pay of 110 of its job ads is 12% above
 * market pay (at market: from 15% below to 19% above market pay)". The bands are the scorecard's own (sentimentBands,
 * reviewBands) and number_bands.json's, which python/number_levels.py writes; the levels themselves are set where they always
 * were (normalizeAnswers, banded, the pay rule): this file only says them in words.
 *
 * It also holds the review sub-ratings' own source (`sub_ratings_source`): the six category ratings may come from another
 * main review page than the overall rating's (`review_numbers_source`), when the page with the most reviews states no
 * categories (Tesla: Glassdoor's 12,192 reviews give 3.6 and nothing more; Indeed's 8,378 give work-life balance 2.9, pay
 * and benefits 3.6, job security 2.8, management 2.8 and culture 3.2).
 */
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { EvidenceSource, ScoreName, ScorecardAnswers, ScorecardConfig } from './CompanyScorecard.js'

interface NumberBands {
  pay: { bands: Array<[number, string]>; section: string; statedPattern: string }
  size: { bands: Array<[number, string]>; words: Record<string, string> }
  reach: { floors: Array<[string, number]> }
  subRatings: string[]
}

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const BANDS_FILE = path.join(moduleDir, 'number_bands.json')
const FALLBACK: NumberBands = {
  pay: { bands: [[1.5, 'way_above_market'], [1.2, 'above_market'], [0.85, 'at_market'], [0, 'below_market']], section: '', statedPattern: '' },
  size: { bands: [], words: {} },
  reach: { floors: [] },
  subRatings: ['rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management', 'rating_culture', 'rating_career'],
}
export const NUMBER_BANDS: NumberBands = existsSync(BANDS_FILE) ? JSON.parse(readFileSync(BANDS_FILE, 'utf8')) as NumberBands : FALLBACK

/** The review page the six category ratings come from, when it isn't the overall rating's page (`sub_ratings_source`). */
export const SUB_RATINGS = 'sub_ratings'
export const SUB_RATING_KEYS = new Set(NUMBER_BANDS.subRatings)

const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const isItem = (value: unknown): value is number => isNumber(value) && Number.isInteger(value)

/**
 * The evidence number a review number cites: a category rating its own page's (`sub_ratings_source`) when one is given,
 * every other number (and a category rating without one) the shared page's (`review_numbers_source`).
 */
export function numberSourceOf(config: ScorecardConfig, score: ScoreName, part: Record<string, any> | undefined, key: string): unknown {
  const shared = config.numberSource[score]
  const own = `${SUB_RATINGS}${config.sourceSuffix}`
  if (score === 'qualityOfLife' && SUB_RATING_KEYS.has(key) && isItem(part?.[own])) return part![own]
  return shared ? part?.[`${shared}${config.sourceSuffix}`] : part?.[`${key}${config.sourceSuffix}`]
}

/** A rating as the tray writes it: 3.6, 4 (never 4.0 or 3.6000001). */
const ratingText = (value: number) => (Math.round(value * 10) / 10).toFixed(1)

/** The rating sentimentBands reads: weighed toward the ordinary rating for its reviews, at one decimal (9.92.0). */
export function bandedRating(value: number): number {
  return Math.round(value * 10 + 1e-6) / 10
}

/** "positive: 3.6 to 4.1 out of 5" for a level of an ordered list of [at least, level] bands, highest first. */
function ratingBandText(bands: Array<[number, string]>, level: string): string {
  const at = bands.findIndex(([, name]) => name === level)
  const name = level.replace(/_/g, ' ')
  if (at < 0) return name
  const [bound] = bands[at]
  if (at === 0) return `${name}: ${bound.toFixed(1)} or more out of 5`
  const top = bands[at - 1][0]
  if (bound <= 0) return `${name}: under ${top.toFixed(1)} out of 5`
  return `${name}: ${bound.toFixed(1)} to ${(top - 0.1).toFixed(1)} out of 5`
}

const PAY_WORDS: Record<string, string> = { way_above_market: 'well above market', above_market: 'above market', at_market: 'at market', below_market: 'below market' }

/** "at market: from 15% below to 19% above market pay". */
export function payBandText(level: string): string {
  const bands = NUMBER_BANDS.pay.bands
  const at = bands.findIndex(([, name]) => name === level)
  const words = PAY_WORDS[level] ?? level.replace(/_/g, ' ')
  if (at < 0) return words
  const pct = (ratio: number) => Math.round((ratio - 1) * 100)
  const side = (p: number) => (p === 0 ? 'market pay' : `${Math.abs(p)}% ${p > 0 ? 'above' : 'below'}`)
  const [bound] = bands[at]
  if (at === 0) return `${words}: ${side(pct(bound))} market pay or more`
  const top = bands[at - 1][0]
  if (bound <= 0) return `${words}: more than ${Math.abs(pct(top))}% below market pay`
  return `${words}: from ${side(pct(bound))} to ${pct(top) - 1}% above market pay`
}

/** compensation's level for a median posted pay that many percent above (+) or below (-) market pay. */
export function payLevelFor(percent: number): string {
  const ratio = 1 + percent / 100
  return NUMBER_BANDS.pay.bands.find(([bound]) => ratio >= bound - 1e-9)?.[1] ?? 'below_market'
}

const PAY_STATED = /the median ad pays (?:the same as|(\d+)% (above|below)) the market pay/i
const PAY_ADS = /measured from (\d[\d,]*) of this employer's US job ads/i

/** The percent and ad count this site's pay item states, from its text. */
export function payStated(text: string | undefined): { percent: number; ads?: number } | undefined {
  const m = PAY_STATED.exec(text ?? '')
  if (!m) return undefined
  const ads = PAY_ADS.exec(text ?? '')
  return { percent: m[1] ? Number(m[1]) * (m[2].toLowerCase() === 'above' ? 1 : -1) : 0, ...(ads ? { ads: Number(ads[1].replace(/,/g, '')) } : {}) }
}

const site = (item: EvidenceSource | undefined) => (item?.domain ? ` on ${item.domain}` : '')
const reviewsText = (item: EvidenceSource | undefined) => (isNumber(item?.reviews) ? `, ${item.reviews.toLocaleString('en-US')} reviews` : '')

/** "3.6 out of 5 on glassdoor.com, 12,192 reviews"; a share "75% on glassdoor.com". */
export function numberFact(config: ScorecardConfig, score: ScoreName, answers: ScorecardAnswers, key: string, evidence?: EvidenceSource[]): string | undefined {
  const part = answers[score] ?? {}
  const value = part[key]
  if (!isNumber(value)) return undefined
  const scale = (config.numbers[score] ?? []).find((number) => number.key === key)?.scale ?? 5
  const item = evidence?.find((source) => source.n === numberSourceOf(config, score, part, key))
  return scale === 5 ? `${ratingText(value)} out of 5${site(item)}${reviewsText(item)}` : `${Math.round(value)}%${site(item)}${reviewsText(item)}`
}

// CompanyScorecard.FINDING_FLOORS (kept here too: this file is imported by CompanyScorecard.ts).
const FLOORED: Record<string, string[]> = { treatment: ['very_respectful', 'respectful', 'mixed', 'poor', 'hostile', 'harassment_or_discrimination'] }

const SUB_WORDS: Record<string, string> = {
  rating_work_life_balance: 'work-life balance', rating_pay_benefits: 'pay and benefits', rating_job_security: 'job security',
  rating_management: 'management', rating_culture: 'culture', rating_career: 'career opportunities',
}

/**
 * The number behind a question's level, with its band, for the tray's chosen option ("Found: ..."); undefined when the
 * level doesn't rest on a stored or stated number.
 */
export function levelFact(config: ScorecardConfig, answers: ScorecardAnswers, key: string, evidence?: EvidenceSource[]): string | undefined {
  const qol = answers.qualityOfLife ?? {}
  const level = (answers.qualityOfLife ?? {})[key] ?? (answers.audit ?? {})[key]
  if (typeof level !== 'string') return undefined
  if (key === 'overall_sentiment') {
    const rating = qol[config.reviewRating]
    if (!isNumber(rating) || rating <= 0 || rating > 5) return undefined
    const item = evidence?.find((source) => source.n === numberSourceOf(config, 'qualityOfLife', qol, config.reviewRating))
    const ev = config.reviewEvidence
    const count = isNumber(item?.reviews) ? item!.reviews : undefined
    const weighed = ev && count !== undefined ? bandedRating(ev.prior + count / (count + ev.prior_reviews) * (rating - ev.prior)) : undefined
    const bands = config.sentimentBands.map((band) => [band.atLeast, band.level] as [number, string])
    const counted = weighed !== undefined && Math.abs(weighed - rating) >= 0.05 ? `, counted as ${ratingText(weighed)} for its few reviews` : ''
    return `${ratingText(rating)} out of 5${site(item)}${reviewsText(item)}${counted} (${ratingBandText(bands, level)})`
  }
  const band = config.reviewBands?.find(([question]) => question === key)
  if (band) {
    const [, ratings, bands, kept] = band
    if (kept.includes(level)) return undefined
    const given = ratings.filter((rating) => isNumber(qol[rating]) && qol[rating] > 0 && qol[rating] <= 5)
    if (given.length === 0) return undefined
    const item = evidence?.find((source) => source.n === numberSourceOf(config, 'qualityOfLife', qol, given[0]))
    const parts = given.map((rating) => `${SUB_WORDS[rating] ?? rating} ${ratingText(qol[rating])}`)
    const mean = given.reduce((sum, rating) => sum + qol[rating], 0) / given.length
    const said = given.length === 1 ? `${parts[0]} out of 5` : `${parts.join(' and ')}, a mean of ${ratingText(mean)} out of 5`
    const shown = bands.find(([bound]) => mean >= bound - 1e-9)?.[1]
    const text = `${said.charAt(0).toUpperCase()}${said.slice(1)}${site(item)}${reviewsText(item)} (${ratingBandText(bands, shown!)})`
    // 9.94.0: a finding's floor below the band (a settled or upheld matter brought by staff, scoringGuide 10.41).
    if (shown !== level && FLOORED[key]?.includes(level) && FLOORED[key].indexOf(level) > FLOORED[key].indexOf(shown!)) {
      return `${text}; held at ${level.replace(/_/g, ' ')} by a matter brought by staff found in search`
    }
    if (shown !== level && !(band[4].includes(level) && shown === bands[0][1])) return undefined
    return text
  }
  if (key === 'compensation') {
    const item = evidence?.find((source) => source.n === qol[`compensation${config.sourceSuffix}`])
    if (!item || (NUMBER_BANDS.pay.section && item.section !== NUMBER_BANDS.pay.section && !/^Pay data/i.test(item.section ?? ''))) return undefined
    const stated = isNumber(qol.pay_vs_market_pct) ? { percent: qol.pay_vs_market_pct, ads: payStated(item.excerpt)?.ads } : payStated(item.excerpt)
    if (!stated) return undefined
    const { percent, ads } = stated
    const how = percent === 0 ? 'the same as market pay' : `${Math.abs(percent)}% ${percent > 0 ? 'above' : 'below'} market pay`
    return `This site's measure: the median posted pay of ${ads ? `${ads.toLocaleString('en-US')} of its` : 'its'} US job ads is ${how} for the same work (${payBandText(level)})`
  }
  if (key === config.sizeTemper?.question) {
    const staff = (answers.audit ?? {}).staff_count
    if (!isNumber(staff) || staff <= 0) return undefined
    const words = NUMBER_BANDS.size.words[level]
    return `${Math.round(staff).toLocaleString('en-US')} staff${words ? ` (${words})` : ''}`
  }
  return undefined
}
