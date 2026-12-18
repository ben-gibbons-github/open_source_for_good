import type { ReactNode } from 'react'
import CitationMarker, { type CitationSource } from './CitationMarker'

export type { CitationSource } from './CitationMarker'

const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g

/**
 * Text with its [n] / [n, m] markers turned into buttons that open their sources. Markers without a known source,
 * or text from before summaries cited sources, stay as plain text.
 */
export function withCitations(text: string, sources: readonly CitationSource[] | undefined, keyPrefix = 'cite', highlight: number | null = null): ReactNode[] {
  if (!text || !sources || sources.length === 0) return [text]
  const byNumber = new Map(sources.map((source) => [source.n, source]))
  const out: ReactNode[] = []
  let cursor = 0
  let index = 0
  for (const match of text.matchAll(CITATION)) {
    const start = match.index ?? 0
    const cited = match[1].split(',').map((n) => byNumber.get(Number(n.trim()))).filter((s): s is CitationSource => Boolean(s))
    if (cited.length === 0) continue
    // The marker takes the place of the space before it too, so it sits against the word it supports.
    const before = text.slice(cursor, start).replace(/\s+$/, '')
    if (before) out.push(before)
    out.push(<CitationMarker key={`${keyPrefix}-${index++}`} sources={cited} highlighted={highlight !== null && cited.some((source) => source.n === highlight)} />)
    cursor = start + match[0].length
  }
  if (cursor === 0) return [text]
  if (cursor < text.length) out.push(text.slice(cursor))
  return out
}

/** The sources a text cites, in the order of their numbers (for the sources list under a summary). */
export function citedSourcesIn(text: string, sources: readonly CitationSource[] | undefined): CitationSource[] {
  if (!text || !sources || sources.length === 0) return []
  const cited = new Set<number>()
  for (const match of text.matchAll(CITATION)) {
    for (const n of match[1].split(',')) cited.add(Number(n.trim()))
  }
  return sources.filter((source) => cited.has(source.n)).sort((a, b) => a.n - b.n)
}
