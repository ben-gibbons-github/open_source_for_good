import { useState } from 'react'
import Icon from './Icon'
import type { CitationSource } from './CitationMarker'
import { citationDateLabel } from './citationFormat'
import { useResolvedSources } from './lazyCitationSources'
import './Citations.css'
import SourceAnchor from './SourceAnchor'

/**
 * The sources a summary cites, under it: a small "Sources · N" line that opens into a list of links. Pointing at (or
 * focusing) a link calls onHighlight with its number, so the summary can light up the markers citing it.
 */
export default function SourcesDisclosure({ sources, onHighlight }: { sources: CitationSource[]; onHighlight: (n: number | null) => void }) {
  const [opened, setOpened] = useState(false)
  // Sources a results page named by number load as the list opens (lazyCitationSources.ts).
  const resolved = useResolvedSources(sources, opened)
  if (sources.length === 0) return null
  return (
    <details className="sources-disclosure" onToggle={(event) => { if (event.currentTarget.open) setOpened(true) }}>
      <summary className="sources-disclosure__summary">
        <Icon name="link" className="sources-disclosure__icon" />
        Sources · {sources.length}
        <Icon name="expand_more" className="sources-disclosure__chevron" />
      </summary>
      {resolved.state !== 'ready' && (
        <div className="citation-popover__status" role="status">{resolved.state === 'loading' ? 'Loading…' : 'Sources unavailable right now.'}</div>
      )}
      {resolved.state === 'ready' && <ol className="sources-disclosure__list" onMouseLeave={() => onHighlight(null)}>
        {resolved.sources.map((source) => (
          <li key={source.n}>
            <SourceAnchor
              url={source.url}
              className="sources-disclosure__link"
              onMouseEnter={() => onHighlight(source.n)}
              onFocus={() => onHighlight(source.n)}
              onBlur={() => onHighlight(null)}
            >
              <span className="citation-popover__n">{source.n}</span>
              <span className="sources-disclosure__text">
                <span className="sources-disclosure__title">{source.title || source.domain}</span>
                <span className="sources-disclosure__meta">{source.domain} · {citationDateLabel(source)}</span>
              </span>
              {source.url && <Icon name="north_east" className="citation-popover__icon" />}
            </SourceAnchor>
          </li>
        ))}
      </ol>}
    </details>
  )
}
