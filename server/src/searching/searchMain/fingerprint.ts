import { createHash } from 'node:crypto'
import { LOCATION_SCORING_VERSION } from '../searchDistance/SearchDistance.js'
import type { SearchPayload } from '../SearchInterfaces.js'
import { seniorityCodesFromPayload } from '../../searchIndex/seniority.js'

/**
 * A one-way fingerprint of a résumé for cache keys: cached searches are told apart without keeping any of
 * the résumé's text (its opening lines are usually the person's name and contact details).
 */
export function resumeFingerprint(resumeText: string): string {
  return resumeText ? createHash('sha256').update(resumeText).digest('base64url').slice(0, 22) : ''
}

export function buildSearchFingerprint(payload: SearchPayload): string {
  const resumeText = typeof payload.resumeText === 'string' ? payload.resumeText : ''

  return JSON.stringify({
    locationScoringVersion: LOCATION_SCORING_VERSION,
    q: String(payload.query ?? '').trim().toLowerCase(),
    resume: resumeFingerprint(resumeText),
    loc: String(payload.locationText ?? ''),
    promptVersionFilter: String(payload.promptVersionFilter ?? '').trim(),
    remote: payload.includeRemoteJobs !== false,
    inPerson: payload.includeInPersonJobs !== false,
    hybrid: payload.includeHybridJobs !== false,
    closed: payload.includeClosedJobs === true,
    middlemen: payload.middlemen === 'exclude' || payload.middlemen === 'only' ? payload.middlemen : 'include',
    seniority: seniorityCodesFromPayload(payload.seniority),
    ratingMode: payload.userRatingMode ?? 'none',
    weights: payload.scoreWeights ?? null,
    salaryBand: payload.salaryBand ?? null,
    salaryModel: payload.salaryModel === 'flat' ? 'flat' : 'curved',
    hiddenUrls: [...(payload.hiddenJobUrls ?? [])].sort(),
    hiddenCo: [...(payload.hiddenCompanies ?? [])].sort(),
    prioritizedImpactCategory: payload.prioritizedEmployerImpactCategory ?? null,
    ratings: payload.userRatings ?? null,
    ratingFilter: payload.userRatingFilter ?? null,
    addedJobs: [...(payload.addedJobs ?? [])]
      .sort((a, b) => String(a.source_url ?? '').localeCompare(String(b.source_url ?? '')))
      .map((j) => ({ url: j.source_url, score: j.userScore })),
  })
}
