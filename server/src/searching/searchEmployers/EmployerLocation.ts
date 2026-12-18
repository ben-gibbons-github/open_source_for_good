import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { hasGenericOrMissingLocation } from '../searchDistance/locationParts.js'

function hasValidCoordinates(job: ScrapedJob): boolean {
  return Number.isFinite(job.location_lat)
    && Number.isFinite(job.location_lon)
    && !(job.location_lat === 0 && job.location_lon === 0)
}

function normalizeLocationForContainment(location: string): string {
  return location
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ')
}

export function deriveEmployerLocation(jobs: ScrapedJob[], locationFallback: string): {
  label: string
  lat: number | null
  lon: number | null
  isFallback: boolean
} {
  const jobsWithValidLocations = jobs.filter((job) => !hasGenericOrMissingLocation(job) && hasValidCoordinates(job))
  if (jobsWithValidLocations.length > 0) {
    const uniqueLocations = new Map<string, string>()
    for (const job of jobsWithValidLocations) {
      const location = String(job.location ?? '').trim().replace(/\s+/g, ' ')
      const normalizedLocation = normalizeLocationForContainment(location)
      if (!uniqueLocations.has(normalizedLocation)) {
        uniqueLocations.set(normalizedLocation, location)
      }
    }

    const locations = Array.from(uniqueLocations.entries())
    const foldedLocations = locations.filter(([normalizedLocation]) => (
      !locations.some(([otherNormalizedLocation]) => (
        otherNormalizedLocation.length > normalizedLocation.length
        && ` ${otherNormalizedLocation} `.includes(` ${normalizedLocation} `)
      ))
    ))

    const representativeJob = jobsWithValidLocations[0]
    return {
      label: foldedLocations.map(([, location]) => location).join(', '),
      lat: representativeJob.location_lat,
      lon: representativeJob.location_lon,
      isFallback: false,
    }
  }

  const fallback = locationFallback.trim()
  const resolvedFallbackJob = jobs.find(hasValidCoordinates)
  return {
    label: fallback,
    lat: resolvedFallbackJob?.location_lat ?? null,
    lon: resolvedFallbackJob?.location_lon ?? null,
    isFallback: true,
  }
}
