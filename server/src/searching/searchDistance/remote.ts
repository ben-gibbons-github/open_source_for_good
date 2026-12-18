import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { detectCountryFromLocation } from './country.js'
import { detectJobCountry, hasGenericOrMissingLocation } from './locationParts.js'
import { toSafeText } from './text.js'
import { indexedDescriptionSignals } from '../../searchIndex/indexedJobInfo.js'
import { descriptionSaysHybrid, descriptionSaysRemote } from '../../scraping/core/remoteFromText.js'

// Light jobs from the search index carry no description; their description's remote/hybrid
// signals come from the index instead (see indexedJobInfo.ts).
// A description counts only when it clearly says how the job is worked (2026-10-19, the owner: "'Located Remotely? N' in
// the job text results in remote = true"; any "remote", as in "remote patient monitoring", had made a job remote).
function descriptionRemote(job: ScrapedJob): boolean {
  const signals = indexedDescriptionSignals(job)
  return signals !== undefined ? signals.includes('remote') : descriptionSaysRemote(toSafeText(job.description))
}

function descriptionHybrid(job: ScrapedJob): boolean {
  const signals = indexedDescriptionSignals(job)
  return signals !== undefined ? signals.includes('hybrid') : descriptionSaysHybrid(toSafeText(job.description))
}

function isUnknownText(value: unknown): boolean {
  const normalized = toSafeText(value).trim()
  return normalized.length === 0
    || normalized === 'unknown'
    || normalized === 'unkown'
    || normalized === 'n/a'
    || normalized === 'na'
}

export function isPurelyRemoteJob(job: ScrapedJob): boolean {
  const loc = toSafeText(job.location)
  const typ = toSafeText(job.remote) + ' ' + toSafeText(job.type)
  const combined = `${loc} ${typ}`
  const hasRemoteSignal = /\bremote\b|\banywhere\b|\bdistributed\b|work from home/.test(combined)
  return hasRemoteSignal
}

/**
 * Hybrid: the job's own fields (location, remote, type) decide first; the description only when they say nothing about how
 * the job is worked (2026-10-18, the owner: a job marked remote showed "(hybrid)", because its description said "hybrid",
 * as in "hybrid cloud").
 */
export function isHybridJob(job: ScrapedJob): boolean {
  const own = `${toSafeText(job.location)} ${toSafeText(job.remote)} ${toSafeText(job.type)}`
  if (/\bhybrid\b/.test(own)) return true
  if (/\bremote\b|\banywhere\b|\bdistributed\b|work from home/.test(own)) return false
  return descriptionHybrid(job)
}

export function hasUnknownLocationAndRemote(job: ScrapedJob): boolean {
  return isUnknownText(job.location) && isUnknownText(job.remote)
}

export function isRemoteWithNoCountryAttached(job: ScrapedJob): boolean {
  if (!isPurelyRemoteJob(job) || !hasGenericOrMissingLocation(job)) {
    return false
  }

  const jobCountry = detectJobCountry(job)
  return jobCountry === null
}

export function isRemoteJob(job: ScrapedJob): boolean {
  if (isHybridJob(job)) {
    return false
  }
  const remoteKeywords = ['remote', 'anywhere', 'distributed', 'work from home']
  const loc = toSafeText(job.location)
  const rem = toSafeText(job.remote)
  const typ = toSafeText(job.type)
  return remoteKeywords.some((kw) => loc.includes(kw) || rem.includes(kw) || typ.includes(kw)) || descriptionRemote(job)
}

export function detectUserCountry(locationText: string): string | null {
  return detectCountryFromLocation(locationText)
}
