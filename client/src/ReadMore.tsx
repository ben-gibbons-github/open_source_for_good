// "Read more" (the owner, 2026-12-10): a job description past 5 lines is folded; an impact summary past 5 lines shows the whole
// sentences that fit as prose, and on "Read more" the rest (from the one that would be cut off) as bullet points.
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import './ReadMore.css'
import { cutAfterLines, sentencesOf } from './readMoreText'
import { withCitations, type CitationSource } from './citationText'

const LINES = 5

/** Runs `measure` on the element now and whenever its size changes (it can be laid out after it mounts). */
function useMeasure(measure: (element: HTMLElement) => void, key: string) {
  const ref = useRef<HTMLDivElement | null>(null)
  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return undefined
    const run = () => { if (element.clientWidth > 0) measure(element) }
    run()
    const observer = new ResizeObserver(run)
    observer.observe(element)
    return () => observer.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-run for new text; `measure` only sets state
  }, [key])
  return ref
}

function Toggle({ open, onClick }: { open: boolean; onClick: () => void }) {
  return (
    <button type="button" className="read-more__toggle" aria-expanded={open} onClick={(event) => { event.stopPropagation(); onClick() }}>
      {open ? 'Show less' : 'Read more…'}
    </button>
  )
}

/** Any block of text, folded after its fifth line. */
export function ReadMoreBlock({ textKey, children }: { textKey: string; children: ReactNode }) {
  const [cut, setCut] = useState<number | null>(null)
  const [openFor, setOpenFor] = useState<string | null>(null)
  const ref = useMeasure((element) => setCut(cutAfterLines(element, LINES)), textKey)
  const open = openFor === textKey
  return (
    <div className="read-more">
      <div className="read-more__clip" style={cut !== null && !open ? { maxHeight: cut } : undefined}>
        <div ref={ref}>{children}</div>
      </div>
      {cut !== null && <Toggle open={open} onClick={() => setOpenFor(open ? null : textKey)} />}
    </div>
  )
}

interface ReadMoreSummaryProps {
  text: string
  sources?: CitationSource[]
  highlight?: number | null
  keyPrefix: string
  paragraphClassName?: string
}

export function ReadMoreSummary({ text, sources, highlight = null, keyPrefix, paragraphClassName }: ReadMoreSummaryProps) {
  const sentences = sentencesOf(text)
  const [fit, setFit] = useState(sentences.length)
  const [openFor, setOpenFor] = useState<string | null>(null)
  const open = openFor === text
  // A hidden copy of the whole summary, one span a sentence, says how many end within the five lines (always at least one).
  const ref = useMeasure((element) => {
    const cut = cutAfterLines(element, LINES)
    const spans = Array.from(element.querySelectorAll<HTMLElement>('[data-sentence]'))
    const top = element.getBoundingClientRect().top
    setFit(cut === null ? spans.length : Math.max(1, spans.filter((span) => span.getBoundingClientRect().bottom - top <= cut + 2).length))
  }, text)
  const shown = sentences.slice(0, fit)
  const rest = sentences.slice(fit)
  return (
    <div className="read-more">
      <div className="read-more__measure" aria-hidden="true" ref={ref}>
        <p className={paragraphClassName}>
          {sentences.map((sentence, i) => <span key={i} data-sentence>{withCitations(sentence, sources, `${keyPrefix}-m${i}`)} </span>)}
        </p>
      </div>
      <p className={paragraphClassName}>{withCitations(shown.join(' '), sources, `${keyPrefix}-s`, highlight)}</p>
      {open && rest.length > 0 && (
        <ul className="read-more__bullets">
          {rest.map((sentence, i) => <li key={i} className={paragraphClassName}>{withCitations(sentence, sources, `${keyPrefix}-b${i}`, highlight)}</li>)}
        </ul>
      )}
      {rest.length > 0 && <Toggle open={open} onClick={() => setOpenFor(open ? null : text)} />}
    </div>
  )
}
