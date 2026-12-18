import { useId, useState } from 'react'
import type { CitedSource } from './employerScorecard'
import './SourceLinks.css'
import SourceAnchor from './SourceAnchor'

const day = (value: string) => {
  const date = new Date(`${value}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
}

/**
 * An answer's sources behind a "Citations (N)" button (the owner's call, 2026-10-05): each opens to its site and link, the
 * date the page states, the day the research ran, what it searched for, and a short excerpt of the search result. A
 * scorecard saved before excerpts were kept shows the links alone.
 */
export function CitationsDrawer({ sources }: { sources?: CitedSource[] }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  if (!sources || sources.length === 0) return null
  const via = sources[0].via
  return (
    <span className="citations" onClick={(event) => event.stopPropagation()}>
      <button type="button" className="citations__toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen((value) => !value)}>
        Citations ({sources.length}){via ? ` via ${via}` : ''}
      </button>
      {open && (
        <span id={id} className="citations__drawer" role="region" aria-label="Citations">
          {sources.map((source) => (
            <span key={source.n} className="citations__item">
              <span className="citations__head">
                <SourceAnchor url={source.url}>[{source.n}] {source.domain}</SourceAnchor>
                {source.title && <span className="citations__title">{source.title}</span>}
              </span>
              <span className="citations__meta">
                {source.published && <span>Published {day(source.published)}</span>}
                {source.retrieved && <span>Retrieved {day(source.retrieved)}</span>}
                {source.search && source.search.length > 0 && <span>Search: {source.search.join(' · ')}</span>}
              </span>
              {source.passage ? (
                <>
                  <span className="citations__label">
                    {source.passageKind === 'checked' ? 'The passage this answer rests on, verified by our claim checker' : 'The passage matched to this answer'}
                  </span>
                  <blockquote className="citations__excerpt" cite={source.url}>{source.passage}</blockquote>
                </>
              ) : source.excerpt && (
                <>
                  <span className="citations__label">The opening of this source</span>
                  <blockquote className="citations__excerpt" cite={source.url}>{source.excerpt}</blockquote>
                </>
              )}
            </span>
          ))}
        </span>
      )}
    </span>
  )
}

/** The sources an answer cites, as small links (domain, the title on hover): the score breakdowns show them by each answer. */
export default function SourceLinks({ sources, label = 'Source' }: { sources?: CitedSource[]; label?: string }) {
  if (!sources || sources.length === 0) return null
  // An answer that cites nothing itself shows the source of the answer it builds on, named.
  const via = sources[0].via
  return (
    <span className="source-links">
      {label}{sources.length > 1 ? 's' : ''}{via ? ` (via ${via})` : ''}:{' '}
      {sources.map((source, i) => (
        <span key={source.n}>
          {i > 0 && ', '}
          <SourceAnchor url={source.url} title={source.title || source.domain} onClick={(event) => event.stopPropagation()}>
            [{source.n}] {source.domain}
          </SourceAnchor>
        </span>
      ))}
    </span>
  )
}

/** Every source behind a score, folded under "Based on N sources" (each with its title, opening in a new tab). */
export function SourceList({ sources }: { sources?: CitedSource[] }) {
  if (!sources || sources.length === 0) return null
  return (
    <details className="source-list" onClick={(event) => event.stopPropagation()}>
      <summary>Based on {sources.length} source{sources.length === 1 ? '' : 's'}</summary>
      <ol>
        {sources.map((source) => (
          <li key={source.n} value={source.n}>
            <SourceAnchor url={source.url}>{source.title || source.domain}</SourceAnchor>
            <span className="source-list__domain"> {source.domain}</span>
          </li>
        ))}
      </ol>
    </details>
  )
}
