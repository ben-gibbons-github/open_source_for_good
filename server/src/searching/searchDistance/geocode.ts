import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { setActiveOperation, clearActiveOperation } from '../../server/ServerActivityTracker.js'
import { lookupCityFallback } from '../../utils/CityFallbackLookup.js'
import { nameToLonLat, normalizeLocationName } from '../../utils/NameToLonLat.js'
import { getCachedLocation, initializeCache } from '../../utils/NameToLonLatCache.js'
import { getEffectiveJobLocation, getJobLocations } from './locationParts.js'
import { isPurelyRemoteJob } from './remote.js'

export async function geocodeUserLocation(
  locationText: string,
  shouldLog = false,
): Promise<{ lat: number; lon: number } | null> {
  if (locationText.trim().length === 0) {
    return null
  }

  const GEOCODE_TIMEOUT_MS = 5000
  const timeoutPromise = new Promise<'timeout'>((resolve) =>
    setTimeout(() => resolve('timeout'), GEOCODE_TIMEOUT_MS),
  )

  try {
    const geoLabel = `geocode:userLocation "${locationText}"`
    setActiveOperation(geoLabel)
    const result = await Promise.race([nameToLonLat(locationText), timeoutPromise])
    clearActiveOperation(geoLabel)

    if (result === 'timeout') {
      const fallback = lookupCityFallback(locationText)
      if (fallback) {
        if (shouldLog) {
          console.warn(`[geocodeUserLocation] Geocoder timed out for "${locationText}", using city fallback: ${JSON.stringify(fallback)}`)
        }
        return fallback
      }
      console.warn(`[geocodeUserLocation] Geocoder timed out for "${locationText}" and no city fallback found`)
      return null
    }

    if (shouldLog) {
      console.log('Geocoding user location:', locationText, '->', result)
    }
    return { lat: result.lat, lon: result.lon }
  } catch {
    const fallback = lookupCityFallback(locationText)
    if (fallback) {
      if (shouldLog) {
        console.warn(`[geocodeUserLocation] Geocoder failed for "${locationText}", using city fallback: ${JSON.stringify(fallback)}`)
      }
      return fallback
    }
    return null
  }
}

const DEFAULT_GEOCODE_CONCURRENCY = 2

// not called as part of search
export async function geocodeJobLocations(jobs: ScrapedJob[], shouldLog = false): Promise<ScrapedJob[]> {

  const hasValidCoords = (job: ScrapedJob): boolean => {
    const { location_lat: lat, location_lon: lon } = job
    return typeof lat === 'number' && typeof lon === 'number' && !isNaN(lat) && !isNaN(lon) && !(lat === 0 && lon === 0)
  }

  const hasAllLocationCoordinates = (job: ScrapedJob): boolean => {
    const locations = getJobLocations(job)
    return locations.length <= 1 || (
      Array.isArray(job.location_coordinates)
      && job.location_coordinates.length === locations.length
      && job.location_coordinates.every((candidate) => Number.isFinite(candidate.lat) && Number.isFinite(candidate.lon))
    )
  }

  const shouldSkipGeocodeForJob = (job: ScrapedJob): boolean => {
    const effectiveLocation = getEffectiveJobLocation(job)
    if (!effectiveLocation) {
      return true
    }
    if (isPurelyRemoteJob(job)) {
      return true
    }
    return false
  }

  setActiveOperation(`geocode:filterNeeding (${jobs.length} jobs)`)
  const jobsNeedingGeocode = jobs.filter((job) => (!hasValidCoords(job) || !hasAllLocationCoordinates(job)) && !shouldSkipGeocodeForJob(job))
  clearActiveOperation('geocode:filterNeeding')

  if (jobsNeedingGeocode.length === 0) {
    return jobs
  }

  setActiveOperation(`geocode:lookupLocations (${jobsNeedingGeocode.length} jobs)`)
  // Resolve each distinct location once, a few at a time. Firing every lookup at
  // once opened tens of thousands of sockets to the geocoder and exhausted the
  // machine's ports. Jobs get coordinates as soon as all of their locations resolve.
  const resolved = new Map<string, { lat: number; lon: number } | null>()
  const labelByKey = new Map<string, string>()
  const jobsByKey = new Map<string, ScrapedJob[]>()
  const pendingCountByJob = new Map<ScrapedJob, number>()

  const finalizeJob = (job: ScrapedJob): void => {
    const locations = getJobLocations(job)
    const validLocations = locations.flatMap((location) => {
      const coordinates = resolved.get(normalizeLocationName(location))
      return coordinates ? [{ label: location, lat: coordinates.lat, lon: coordinates.lon }] : []
    })

    if (validLocations.length > 0) {
      job.location_lat = validLocations[0].lat
      job.location_lon = validLocations[0].lon
      job.location_coordinates = locations.length > 1 ? validLocations : undefined
    } else {
      job.location_lat = NaN
      job.location_lon = NaN
      job.location_coordinates = undefined
    }
  }

  const markResolved = (key: string, coordinates: { lat: number; lon: number } | null): void => {
    resolved.set(key, coordinates)
    for (const job of jobsByKey.get(key) ?? []) {
      const remaining = (pendingCountByJob.get(job) ?? 1) - 1
      pendingCountByJob.set(job, remaining)
      if (remaining === 0) finalizeJob(job)
    }
  }

  for (const job of jobsNeedingGeocode) {
    const keys = new Set(getJobLocations(job).map((location) => {
      const key = normalizeLocationName(location)
      if (!labelByKey.has(key)) labelByKey.set(key, location)
      return key
    }))
    pendingCountByJob.set(job, keys.size)
    for (const key of keys) {
      const dependents = jobsByKey.get(key)
      if (dependents) dependents.push(job)
      else jobsByKey.set(key, [job])
    }
  }

  // Cached locations first: they need no network, so most jobs are placed right away.
  await initializeCache()
  const uncachedKeys: string[] = []
  for (const key of jobsByKey.keys()) {
    const cached = key ? getCachedLocation(key) : undefined
    if (cached) markResolved(key, cached)
    else uncachedKeys.push(key)
  }

  const concurrency = Math.max(1, Number(process.env.GEOCODE_CONCURRENCY) || DEFAULT_GEOCODE_CONCURRENCY)
  let nextIndex = 0
  await Promise.all(Array.from({ length: Math.min(concurrency, uncachedKeys.length) }, async () => {
    while (nextIndex < uncachedKeys.length) {
      const key = uncachedKeys[nextIndex++]
      let coordinates: { lat: number; lon: number } | null = null
      try {
        coordinates = key ? await nameToLonLat(labelByKey.get(key) ?? key) : null
      } catch {
        coordinates = null
      }
      markResolved(key, coordinates)
    }
  }))
  clearActiveOperation('geocode:lookupLocations')

  return jobs
}
