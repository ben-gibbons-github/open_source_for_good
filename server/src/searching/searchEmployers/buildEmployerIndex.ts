import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { getOrCreateEmployer } from '../../scraping/core/ScrapedEmployerCache.js'
import { getEmployerImpactCategoriesForJob } from '../EmployerImpactCategoryStore.js'
import { deriveEmployerLocation } from './EmployerLocation.js'
import type { EmployerRecord } from './EmployerSearchInterfaces.js'

function normalizeCompanyName(value: string | undefined | null): string {
  return String(value ?? '').trim().toLowerCase()
}

// Rebuilding this index touches every job in the corpus, so it's cached by the identity of the jobs
// array. The server replaces that array wholesale on rescrape (see index.ts's `JOBS` variable), so
// reference equality is a cheap, correct invalidation signal — no explicit cache-clear wiring needed.
let cachedJobsRef: ScrapedJob[] | null = null
let cachedIndex: EmployerRecord[] = []
let cachedByName: Map<string, EmployerRecord> = new Map()

function buildIndex(jobs: ScrapedJob[]): EmployerRecord[] {
  const groups = new Map<string, ScrapedJob[]>()
  const displayNameByKey = new Map<string, string>()

  for (const job of jobs) {
    const displayName = String(job.company_name ?? '').trim() || 'Unknown Employer'
    const key = normalizeCompanyName(displayName)
    if (!key) {
      continue
    }
    if (!groups.has(key)) {
      groups.set(key, [])
      displayNameByKey.set(key, displayName)
    }
    groups.get(key)!.push(job)
  }

  const records: EmployerRecord[] = []
  for (const [key, companyJobs] of groups) {
    const employer = getOrCreateEmployer(companyJobs[0])
    const location = deriveEmployerLocation(companyJobs, employer.location_fallback ?? '')
    records.push({
      name: displayNameByKey.get(key) ?? employer.name,
      jobs: companyJobs,
      employer,
      locationLabel: location.label,
      locationLat: location.lat,
      locationLon: location.lon,
      locationIsFallback: location.isFallback,
      employerImpactCategories: getEmployerImpactCategoriesForJob({ company_name: displayNameByKey.get(key) }),
    })
  }

  return records
}

export function getEmployerIndex(jobs: ScrapedJob[]): EmployerRecord[] {
  if (jobs !== cachedJobsRef) {
    cachedIndex = buildIndex(jobs)
    cachedByName = new Map(cachedIndex.map((record) => [normalizeCompanyName(record.name), record]))
    cachedJobsRef = jobs
  }
  return cachedIndex
}

export function getEmployerRecordByName(jobs: ScrapedJob[], name: string): EmployerRecord | null {
  getEmployerIndex(jobs) // ensures the cache is fresh/built for the current jobs array
  return cachedByName.get(normalizeCompanyName(name)) ?? null
}
