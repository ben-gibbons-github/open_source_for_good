import { getCachedLocationSearch, setCachedLocationSearch } from './LocationSearchCache.js'
import { parsePostalQuery } from './postal.js'
import { fetchFromOpenMeteo, fetchFromZippopotam } from './providers.js'
import type { LocationOption } from './types.js'
import { dedupeAndLimit, LOCATION_RESULT_LIMIT } from './utils.js'

export type { LocationOption } from './types.js'

export async function searchLocationsOpenStreetMap(query: string): Promise<LocationOption[]> {
  const normalizedQuery = query.trim().toLowerCase()
  if (normalizedQuery.length < 2) {
    return []
  }

  const cached = await getCachedLocationSearch(normalizedQuery)
  if (cached) {
    return cached
  }

  const providers: Promise<LocationOption[]>[] = []
  const postalQuery = parsePostalQuery(query)

  if (postalQuery) {
    providers.push(fetchFromZippopotam(postalQuery).catch(() => []))
  }

  // Not OpenStreetMap's Nominatim: these suggestions follow the visitor's typing, and Nominatim's usage policy forbids
  // autocomplete on its API (and allows one request a second for the whole site). A search's own place is still found
  // through it (NameToLonLat, paced), one request per search typed (2026-10-06 security audit).
  providers.push(fetchFromOpenMeteo(query).catch(() => []))

  const providerResults = await Promise.all(providers)
  const merged = providerResults.flat()
  const deduped = dedupeAndLimit(merged, LOCATION_RESULT_LIMIT)

  if (deduped.length > 0) {
    await setCachedLocationSearch(normalizedQuery, deduped)
  }

  return deduped
}
