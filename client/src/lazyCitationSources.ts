import { useEffect, useState } from 'react'
import { socket } from './socket'
import type { CitationSource } from './CitationMarker'
import { resolveStandIns } from './citationStandIns'

export { citationSourcesOf } from './citationStandIns'

// 2026-10-17: a results page names its employers' cited sources by number (`sourceNumbers`) and employer (`sourcesOf`)
// instead of carrying them (half of each page; server socketPage.ts). Each number stands in as a source with only its
// number until a citation popover or a sources list opens; then the employer's sources are asked for once
// ('employer:sources') and kept for the session. Payloads that carry `sources` (job pages, the companies tab) are used as
// they are.

const TIMEOUT_MS = 10_000
const requests = new Map<string, Promise<CitationSource[] | null>>()

function requestKey(employer: string, numbers: readonly number[]): string {
  return `${employer.trim().toLowerCase()}\u0000${numbers.join(',')}`
}

/** The employer's sources for these numbers (as the page would have carried them); null when the server didn't answer. */
export function fetchCitationSources(employer: string, numbers: readonly number[]): Promise<CitationSource[] | null> {
  const key = requestKey(employer, numbers)
  const known = requests.get(key)
  if (known) return known
  const request = new Promise<CitationSource[] | null>((resolve) => {
    const timer = window.setTimeout(() => resolve(null), TIMEOUT_MS)
    socket.emit('employer:sources', { employerName: employer, numbers }, (response: { sources?: CitationSource[]; error?: string }) => {
      window.clearTimeout(timer)
      resolve(response && !response.error && Array.isArray(response.sources) ? response.sources : null)
    })
  })
  // A failed ask is tried again next time.
  request.then((sources) => { if (!sources) requests.delete(key) })
  requests.set(key, request)
  return request
}

export type ResolvedSources = { state: 'ready'; sources: CitationSource[] } | { state: 'loading' } | { state: 'failed' }

/**
 * `sources` as they are shown: as given when none is a stand-in; otherwise, once `active` (the popover or list is open),
 * each stand-in replaced by the source it stands for (the server answers the page's list in its order: the same place).
 */
export function useResolvedSources(sources: readonly CitationSource[], active: boolean): ResolvedSources {
  const lazy = sources.find((source) => source.lazy)?.lazy
  const [loaded, setLoaded] = useState<{ key: string; sources: CitationSource[] | null } | null>(null)
  const key = lazy ? requestKey(lazy.employer, lazy.numbers) : ''
  useEffect(() => {
    if (!lazy || !active || loaded?.key === key) return
    let cancelled = false
    fetchCitationSources(lazy.employer, lazy.numbers).then((result) => {
      if (!cancelled) setLoaded({ key, sources: result })
    })
    return () => { cancelled = true }
  }, [lazy, active, key, loaded?.key])
  if (!lazy) return { state: 'ready', sources: [...sources] }
  if (!loaded || loaded.key !== key) return { state: 'loading' }
  if (!loaded.sources) return { state: 'failed' }
  return { state: 'ready', sources: resolveStandIns(sources, loaded.sources) }
}
