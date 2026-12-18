import { useLayoutEffect } from 'react'
import { createPortal } from 'react-dom'
import Icon from './Icon'
import { citationDateLabel } from './citationFormat'
import { useResolvedSources } from './lazyCitationSources'
import { useAnchoredPopover } from './useAnchoredPopover'
import './Citations.css'
import SourceAnchor from './SourceAnchor'

/** A page an employer summary cites as [n] (the server's aiPayload.sources: only the ones cited). */
export interface CitationSource {
  n: number
  domain: string
  title: string
  url: string
  date?: string
  /** The date the page text states when it adds to `date` (server SourceDates), and whether `date` is a year with no month. */
  textDate?: string
  dateYearOnly?: boolean
  /** A stand-in from a results page that names its sources by number: the employer and numbers to ask for (lazyCitationSources.ts). */
  lazy?: { employer: string; numbers: number[] }
  /** The stand-in's place in that list. */
  lazyIndex?: number
}

/** A citation marker: its numbers, and a popover (hover, focus or tap) listing its sources as links. */
export default function CitationMarker({ sources, highlighted = false }: { sources: CitationSource[]; highlighted?: boolean }) {
  const { open, anchorRef, popoverRef, style, anchorHandlers, popoverHandlers, togglePinned, place } = useAnchoredPopover<HTMLButtonElement>()
  const label = sources.map((source) => source.n).join(', ')
  // Sources a results page named by number load as the popover opens (lazyCitationSources.ts).
  const resolved = useResolvedSources(sources, open)
  useLayoutEffect(() => {
    if (open) place()
  }, [open, place, resolved.state])

  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        className={`citation-marker${open ? ' citation-marker--open' : ''}${highlighted ? ' citation-marker--highlighted' : ''}`}
        aria-label={`Sources ${label}`}
        aria-expanded={open}
        {...anchorHandlers}
        onClick={(event) => {
          // The card or drawer around the summary has its own click action.
          event.stopPropagation()
          togglePinned()
        }}
      >
        {label}
      </button>
      {open && createPortal(
        <div
          ref={popoverRef}
          className="citation-popover"
          role="dialog"
          aria-label={`Sources ${label}`}
          style={style}
          {...popoverHandlers}
          onClick={(event) => event.stopPropagation()}
        >
          <div className="citation-popover__head">{sources.length === 1 ? 'Source' : 'Sources'}</div>
          {resolved.state !== 'ready' && (
            <div className="citation-popover__status" role="status">{resolved.state === 'loading' ? 'Loading…' : 'Sources unavailable right now.'}</div>
          )}
          {resolved.state === 'ready' && <ol className="citation-popover__list">
            {resolved.sources.map((source) => (
              <li key={source.n}>
                <SourceAnchor url={source.url} className="citation-popover__link">
                  <span className="citation-popover__n">{source.n}</span>
                  <span className="citation-popover__text">
                    <span className="citation-popover__title">{source.title || source.domain}</span>
                    <span className="citation-popover__meta">
                      {source.domain} · {citationDateLabel(source)}
                    </span>
                  </span>
                  {source.url && <Icon name="north_east" className="citation-popover__icon" />}
                </SourceAnchor>
              </li>
            ))}
          </ol>}
        </div>,
        document.body,
      )}
    </>
  )
}
