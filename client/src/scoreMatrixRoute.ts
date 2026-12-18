import { useCallback, useEffect, useState } from 'react'
import type { ScorecardScoreName } from './employerScorecard'

// An employer's whole scorecard for one score opens over the app at /employer/<name>/impact-breakdown,
// /employer/<name>/qol-breakdown or /employer/<name>/org-health-breakdown (a link that can be shared); this follows the
// address bar and the back button, as the site pages do (sitePageRoute.ts). The name is the employer's own, with spaces
// as "+" (a "+" in a name is %2B).

export interface ScoreMatrixRoute {
  employerName: string
  score: ScorecardScoreName
}

const SLUGS: Record<ScorecardScoreName, string> = { impact: 'impact-breakdown', qualityOfLife: 'qol-breakdown', audit: 'org-health-breakdown' }
const PATH = /^\/employer\/([^/]+)\/(impact|qol|org-health)-breakdown\/?$/

function routeFromPath(pathname: string): ScoreMatrixRoute | null {
  const match = PATH.exec(pathname)
  if (!match) return null
  try {
    const employerName = decodeURIComponent(match[1].replace(/\+/g, '%20')).trim()
    const score = (Object.keys(SLUGS) as ScorecardScoreName[]).find((name) => SLUGS[name] === `${match[2]}-breakdown`)
    return employerName && score ? { employerName, score } : null
  } catch {
    return null
  }
}

export function scoreMatrixPath(employerName: string, score: ScorecardScoreName): string {
  return `/employer/${encodeURIComponent(employerName.trim()).replace(/%20/g, '+')}/${SLUGS[score]}`
}

/** Opens an employer's scorecard tray from anywhere: goes to its address and tells useScoreMatrix. */
export function openScoreMatrix(employerName: string, score: ScorecardScoreName): void {
  const path = scoreMatrixPath(employerName, score)
  if (window.location.pathname !== path) window.history.pushState(null, '', `${path}${window.location.hash}`)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

/**
 * A shared link opened on its own (no app address after #) shows the employer's page under the tray, so closing it
 * lands there. Run before the app reads its address.
 */
export function prepareScoreMatrixLink(): void {
  const route = routeFromPath(window.location.pathname)
  if (route && !window.location.hash.replace(/^#\/?/, '')) {
    window.history.replaceState(null, '', `${window.location.pathname}#/companies?${new URLSearchParams({ company: route.employerName })}`)
  }
}

/** Which employer's scorecard tray is open (and for which score), following the address bar and the back button. */
export function useScoreMatrix(): { route: ScoreMatrixRoute | null; switchScore: (score: ScorecardScoreName) => void; close: () => void } {
  const [route, setRoute] = useState<ScoreMatrixRoute | null>(() => (typeof window === 'undefined' ? null : routeFromPath(window.location.pathname)))

  useEffect(() => {
    const onPopState = () => setRoute(routeFromPath(window.location.pathname))
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // Another score of the same employer: the address changes without a new history entry.
  const switchScore = useCallback((score: ScorecardScoreName) => {
    const current = routeFromPath(window.location.pathname)
    if (!current) return
    window.history.replaceState(null, '', `${scoreMatrixPath(current.employerName, score)}${window.location.hash}`)
    setRoute({ ...current, score })
  }, [])

  const close = useCallback(() => {
    if (routeFromPath(window.location.pathname)) window.history.pushState(null, '', `/${window.location.hash}`)
    setRoute(null)
  }, [])

  return { route, switchScore, close }
}
