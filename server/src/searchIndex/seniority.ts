import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { experienceYearsFromText, metaValue, SENIORITY_LEVELS, seniorityFromTitle, type SeniorityLevel } from '../scraping/core/JobMetaTags.js'

// A job's seniority for the search filter (the owner's ask, 2026-10-04: a friend "wished she could filter for entry
// level"). The search index keeps it as a small number per job (jobs.seniority, 0 when the posting doesn't say), so a
// search for one level is answered by the index itself, as the country buckets are, not by thinning the candidates.

/** Index codes: 0 means the posting doesn't say. */
export const SENIORITY_CODE: Record<SeniorityLevel, number> = {
  intern: 1, entry: 2, mid: 3, senior: 4, lead: 5, manager: 6, director: 7, executive: 8,
}
const LEVEL_BY_CODE = new Map<number, SeniorityLevel>(SENIORITY_LEVELS.map((level) => [SENIORITY_CODE[level], level]))

export function seniorityName(code: number | null | undefined): SeniorityLevel | null {
  return LEVEL_BY_CODE.get(Number(code)) ?? null
}

/**
 * The level the experience a posting asks for implies: up to a year or two ("0-2", "1+") is entry level, 2-4 years mid,
 * 5 or more senior; null when it names none.
 */
export function levelFromExperience(years: string | null | undefined): SeniorityLevel | null {
  const match = String(years ?? '').match(/^(\d{1,2})(?:\+|-(\d{1,2}))$/)
  if (!match) return null
  const min = Number(match[1])
  const max = match[2] === undefined ? null : Number(match[2])
  if (min <= 1 && (max === null || max <= 3)) return 'entry'
  if (min >= 5) return 'senior'
  return min >= 2 ? 'mid' : null
}

/**
 * A job's level: the posting's own seniority tag (its source's label, or its title read when it was saved), else its
 * title, else the experience its description asks for; null when nothing says.
 */
export function jobSeniorityLevel(job: Pick<ScrapedJob, 'name' | 'meta'>, description = ''): SeniorityLevel | null {
  const tagged = metaValue(job.meta, 'seniority')
  if (tagged && tagged in SENIORITY_CODE) return tagged as SeniorityLevel
  const fromTitle = seniorityFromTitle(String(job.name ?? ''))
  if (fromTitle) return fromTitle
  return levelFromExperience(metaValue(job.meta, 'experience_years') ?? (description ? experienceYearsFromText(description) : null))
}

export function jobSeniorityCode(job: Pick<ScrapedJob, 'name' | 'meta'>, description = ''): number {
  const level = jobSeniorityLevel(job, description)
  return level ? SENIORITY_CODE[level] : 0
}

/** The levels a search asks for (`seniority`: a level name or a list of them), as index codes; [] for any level. */
export function seniorityCodesFromPayload(value: unknown): number[] {
  const names = (Array.isArray(value) ? value : [value]).map((name) => String(name ?? '').trim().toLowerCase())
  const codes = names.flatMap((name) => (name in SENIORITY_CODE ? [SENIORITY_CODE[name as SeniorityLevel]] : []))
  return [...new Set(codes)].sort((a, b) => a - b)
}
