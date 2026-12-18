import type { CitationSource } from './CitationMarker'

// The pure half of lazyCitationSources.ts (2026-10-17): a results page's cited sources named by number stand in as
// number-only sources until shown, then each is replaced by the source it stands for. No imports but types, so the
// server's tests can check it against what the page used to carry (server ioOnEmployerSources.test.ts).

/** A payload as a results page sends it: its sources inline, or their numbers and employer. */
export interface CitedSourcesPayload {
  sources?: CitationSource[]
  sourceNumbers?: number[]
  sourcesOf?: string
}

const standInsByPayload = new WeakMap<object, CitationSource[]>()

/** The payload's sources, or stand-ins (number only) that load when shown; the same array for the same payload. */
export function citationSourcesOf(payload: CitedSourcesPayload | null | undefined): CitationSource[] | undefined {
  if (!payload) return undefined
  if (payload.sources) return payload.sources
  const numbers = payload.sourceNumbers
  const employer = payload.sourcesOf
  if (!Array.isArray(numbers) || numbers.length === 0 || !employer) return undefined
  const known = standInsByPayload.get(payload)
  if (known) return known
  const lazy = { employer, numbers }
  const standIns = numbers.map((n, index) => ({ n, domain: '', title: '', url: '', lazy, lazyIndex: index }))
  standInsByPayload.set(payload, standIns)
  return standIns
}

/**
 * `sources` with each stand-in replaced by the source it stands for in `answered` (the server answers the page's list in
 * its order: the same place); a scorecard saved again since the page was sent can answer another list, matched by number.
 */
export function resolveStandIns(sources: readonly CitationSource[], answered: readonly CitationSource[]): CitationSource[] {
  const byNumber = new Map(answered.map((source) => [source.n, source]))
  const real = (source: CitationSource) => {
    if (!source.lazy) return source
    const placed = source.lazyIndex !== undefined ? answered[source.lazyIndex] : undefined
    return placed && placed.n === source.n && answered.length === source.lazy.numbers.length ? placed : byNumber.get(source.n)
  }
  return sources.map(real).filter((source): source is CitationSource => Boolean(source))
}
