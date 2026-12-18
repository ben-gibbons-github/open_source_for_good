import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { detectCountryFromLocation, detectCountryFromTextValue, detectNamedCountryFromLocation, isCountryName } from './country.js'
import { toSafeText } from './text.js'
import { getIndexedJobInfo } from '../../searchIndex/indexedJobInfo.js'

export function parseJobLocations(location: string): string[] {
  const parts = String(location ?? '')
    .split(';')
    .map((part) => part.trim())
    .filter(Boolean)

  if (parts.length <= 1) {
    return parts
  }

  const finalPart = parts.at(-1) ?? ''
  const finalPartIsCountry = isCountryName(finalPart)

  if (!finalPartIsCountry) {
    return parts
  }

  // A part qualified with its own state or country ("Austin, TX", "London, UK") keeps it; a bare
  // place name ("Austin", "New York") takes the shared country.
  return parts.slice(0, -1).map((part) => isCountryName(part) || (part.includes(',') && detectNamedCountryFromLocation(part))
    ? part
    : `${part}, ${finalPart}`)
}

export function getLocationFallback(job: ScrapedJob): string {
  return String(job.scrapedEmployer?.location_fallback ?? '').trim()
}

export function hasGenericOrMissingLocation(job: ScrapedJob): boolean {
  const location = toSafeText(job.location).trim()
  if (!location || location === 'unknown' || location === 'n/a' || location === 'na') {
    return true
  }

  return /^(remote|anywhere|distributed|work from home|remote only|remote role|remote job)$/i.test(location)
}

export function getEffectiveJobLocation(job: ScrapedJob): string {
  return hasGenericOrMissingLocation(job) ? getLocationFallback(job) : String(job.location ?? '').trim()
}

export function getJobLocations(job: ScrapedJob): string[] {
  return parseJobLocations(getEffectiveJobLocation(job))
}

// Light jobs from the search index carry the description's country instead of the description.
function descriptionCountry(job: ScrapedJob): string | null {
  const info = getIndexedJobInfo(job)
  return info ? info.descriptionCountry : detectCountryFromTextValue(`${job.description} ${job.type}`)
}

export function detectJobCountry(job: ScrapedJob, preferredLocation?: string | null, preferredCountry?: string | null): string | null {
  const preferredLocationCountry = preferredLocation ? detectCountryFromLocation(preferredLocation) : null
  if (preferredLocationCountry) {
    return preferredLocationCountry
  }

  const listedCountries = getJobLocations(job)
    .map((location) => detectCountryFromLocation(location))
    .filter((country): country is string => country !== null)
  if (preferredCountry && listedCountries.includes(preferredCountry)) {
    return preferredCountry
  }

  return listedCountries[0]
    ?? detectCountryFromLocation(getLocationFallback(job))
    ?? descriptionCountry(job)
}
